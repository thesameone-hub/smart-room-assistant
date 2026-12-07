#include <algorithm>
#include <array>
#include <cassert>
#include <cstring>
#include <memory>

#include "nvs_storage.hpp"
#include "page_preferences.h"

using namespace esphome::cgdn1_display;

struct PowerCut {};

class NorPartition final : public nvs::Partition {
 public:
  static constexpr size_t SECTOR_SIZE = 4096;
  std::array<uint8_t, 4 * SECTOR_SIZE> bytes;
  size_t operations = 0;
  size_t erase_count = 0;
  size_t cut_at = 0;
  size_t cut_offset = 0;
  size_t cut_size = 0;
  bool tear = false;

  NorPartition() { bytes.fill(0xff); }
  const char *get_partition_name() override { return "nvs"; }
  uint32_t get_address() override { return 0; }
  uint32_t get_size() override { return bytes.size(); }
  bool get_readonly() override { return false; }

  esp_err_t read(size_t offset, void *out, size_t size) override {
    assert(offset <= bytes.size() && size <= bytes.size() - offset);
    std::memcpy(out, bytes.data() + offset, size);
    return ESP_OK;
  }
  esp_err_t read_raw(size_t offset, void *out, size_t size) override {
    return read(offset, out, size);
  }
  esp_err_t write(size_t offset, const void *in, size_t size) override {
    assert(offset <= bytes.size() && size <= bytes.size() - offset);
    const auto *input = static_cast<const uint8_t *>(in);
    const bool cut = ++operations == cut_at;
    const size_t count = cut ? (tear ? size / 2 : 0) : size;
    for (size_t i = 0; i < count; ++i)
      bytes[offset + i] &= input[i];
    if (cut) {
      cut_offset = offset;
      cut_size = size;
      throw PowerCut{};
    }
    return ESP_OK;
  }
  esp_err_t write_raw(size_t offset, const void *in, size_t size) override {
    return write(offset, in, size);
  }
  esp_err_t erase_range(size_t offset, size_t size) override {
    assert(offset % SECTOR_SIZE == 0 && size % SECTOR_SIZE == 0);
    assert(offset <= bytes.size() && size <= bytes.size() - offset);
    ++erase_count;
    const bool cut = ++operations == cut_at;
    const size_t count = cut ? (tear ? size / 2 : 0) : size;
    std::fill_n(bytes.data() + offset, count, 0xff);
    if (cut) {
      cut_offset = offset;
      cut_size = size;
      throw PowerCut{};
    }
    return ESP_OK;
  }
};

static std::unique_ptr<nvs::Storage> storage;
static bool fail_commit = false;
static bool fail_readback = false;
static size_t writes = 0;

static void boot(NorPartition &nor) {
  storage.reset(new (std::nothrow) nvs::Storage(&nor));
  assert(storage && storage->init(0, 4) == ESP_OK);
}

// Adapt the firmware's C calls to the real IDF Storage object and allow API-level fault injection.
extern "C" esp_err_t nvs_open(const char *name, nvs_open_mode_t mode, nvs_handle_t *handle) {
  uint8_t ns;
  const auto result = storage->createOrOpenNamespace(name, mode == NVS_READWRITE, ns);
  if (result == ESP_OK) *handle = ns | (mode == NVS_READWRITE ? 0x100 : 0);
  return result;
}
extern "C" esp_err_t nvs_set_blob(nvs_handle_t handle, const char *key, const void *bytes, size_t size) {
  assert(handle & 0x100);
  ++writes;
  return storage->writeItem(handle & 0xff, nvs::ItemType::BLOB, key, bytes, size);
}
extern "C" esp_err_t nvs_get_blob(nvs_handle_t handle, const char *key, void *bytes, size_t *size) {
  if ((handle & 0x100) && fail_readback) return ESP_FAIL;
  size_t actual = 0;
  const auto result = storage->getItemDataSize(handle & 0xff, nvs::ItemType::BLOB, key, actual);
  if (result != ESP_OK) return result;
  if (*size < actual) return ESP_ERR_NVS_INVALID_LENGTH;
  *size = actual;
  return storage->readItem(handle & 0xff, nvs::ItemType::BLOB, key, bytes, actual);
}
extern "C" esp_err_t nvs_commit(nvs_handle_t) { return fail_commit ? ESP_FAIL : ESP_OK; }
extern "C" void nvs_close(nvs_handle_t) {}

static smart_wire::Encoded raw(const SmartSettings &settings) {
  const auto record = smart_wire::encode(settings);
  // The encoder picks the smallest format that holds the settings; any other length is a defect.
  assert(record.size == sizeof(UiPrefs) || record.size == smart_wire::V3_RECORD_SIZE ||
         record.size == smart_wire::V4_RECORD_SIZE || record.size == smart_wire::V5_RECORD_SIZE ||
         record.size == smart_wire::V6_RECORD_SIZE || record.size == smart_wire::V7_RECORD_SIZE ||
         record.size == smart_wire::V8_RECORD_SIZE);
  return record;
}

static void save(PagePreferences &prefs, const SmartSettings &settings, uint32_t now) {
  assert(prefs.update(settings, now));
  prefs.flush(now);
}

static bool status(const PagePreferences &prefs, std::string_view expected) {
  return prefs.status() == expected;
}

static size_t verify_cuts(NorPartition &seed, const SmartSettings &old, const SmartSettings &next,
                          bool &reclaimed, size_t &missing, bool verify_neighbors = false) {
  // Measure the complete transaction on an independent copy before cutting each mutation.
  auto complete = seed;
  boot(complete);
  PagePreferences writer;
  writer.load();
  const auto before = complete.operations;
  const auto erases = complete.erase_count;
  save(writer, next, 0);
  assert(status(writer, "stored"));
  const auto count = complete.operations - before;
  reclaimed |= complete.erase_count > erases;
  assert(count > 0);

  for (size_t step = 1; step <= count; ++step) {
    for (const bool tear : {false, true}) {
      auto flash = seed;
      boot(flash);
      PagePreferences interrupted;
      interrupted.load();
      flash.cut_at = flash.operations + step;
      flash.tear = tear;
      try {
        save(interrupted, next, 0);
        assert(false);
      } catch (const PowerCut &) {
        assert(!status(interrupted, "stored"));
      }
      flash.cut_at = 0;
      for (int restart = 0; restart != 2; ++restart) {
        boot(flash);
        PagePreferences reopened;
        const auto attempts = writes;
        reopened.load();
        reopened.tick(PagePreferences::WRITE_INTERVAL_MS);
        assert(writes == attempts);
        if (verify_neighbors) {
          nvs_handle_t handle;
          assert(nvs_open("esphome", NVS_READONLY, &handle) == ESP_OK);
          for (int key = 0; key != 23; ++key) {
            const auto name = "fixture_" + std::to_string(key);
            int value;
            size_t size = sizeof(value);
            assert(nvs_get_blob(handle, name.c_str(), &value, &size) == ESP_OK && value == key);
          }
        }
        const auto actual = raw(reopened.settings()).bytes;
        if (status(reopened, "stored")) {
          assert(actual == raw(old).bytes || actual == raw(next).bytes);
        } else {
          assert(status(reopened, "defaults") || status(reopened, "error"));
          assert(actual == raw(SmartSettings{}).bytes);
          if (restart == 0) {
            ++missing;
            std::printf("no record: %zu->%zu bytes, mutation %zu/%zu, offset %zu span %zu, torn=%d reclamation=%d\n",
                        raw(old).size, raw(next).size, step, count, flash.cut_offset, flash.cut_size,
                        tear, complete.erase_count > erases);
          }
        }
      }
    }
  }
  storage.reset();
  return count * 2;
}

// The 85-byte IU v8 form that production stores once Productivity settings exist.
static void v8_cases() {
  SmartSettings v7, v8a, v8b;
  v7.clock_24h = 1;
  v7.dim_minutes = 10;
  v8a = v7;
  v8a.productivity_mode = 1;
  v8b = v8a;
  v8b.layouts[0] = SENSOR_MODERN;
  assert(raw(v7).size == smart_wire::V7_RECORD_SIZE);
  assert(raw(v8a).size == smart_wire::V8_RECORD_SIZE && raw(v8b).size == smart_wire::V8_RECORD_SIZE);

  NorPartition seed;
  boot(seed);
  PagePreferences writer;
  writer.load();
  save(writer, v7, 0);
  bool reclaimed = false;
  size_t missing = 0;
  size_t scenarios = verify_cuts(seed, v7, v8a, reclaimed, missing);  // upgrade of an older record
  boot(seed);
  PagePreferences upgraded;
  upgraded.load();
  assert(status(upgraded, "stored") && raw(upgraded.settings()).bytes == raw(v7).bytes);
  save(upgraded, v8a, 0);
  scenarios += verify_cuts(seed, v8a, v8b, reclaimed, missing);

  // Loading an existing record writes nothing, so an upgrade alone cannot disturb it.
  boot(seed);
  const auto attempts = writes;
  PagePreferences quiet;
  quiet.load();
  quiet.tick(10 * PagePreferences::WRITE_INTERVAL_MS);
  assert(writes == attempts && status(quiet, "stored") && raw(quiet.settings()).bytes == raw(v8a).bytes);

  // Capacity floor: fill other namespaces until only the gate's 88 entries remain available
  // beyond the empty reclaim page, then replace the record many times.
  nvs_handle_t handle;
  assert(nvs_open("esphome", NVS_READWRITE, &handle) == ESP_OK);
  for (int key = 0; key != 23; ++key) {
    const auto name = "fixture_" + std::to_string(key);
    assert(nvs_set_blob(handle, name.c_str(), &key, sizeof(key)) == ESP_OK);
  }
  nvs_handle_t filler;
  assert(nvs_open("stock", NVS_READWRITE, &filler) == ESP_OK);
  const auto available = [] {
    nvs_stats_t stats{};
    assert(storage->fillStats(stats) == ESP_OK);
    assert(stats.total_entries == 4 * 126);
    return static_cast<int>(stats.free_entries) - 126;
  };
  uint32_t value = 7;
  int added = 0;
  while (available() > 88) {
    const auto name = "s" + std::to_string(added++);
    assert(nvs_set_blob(filler, name.c_str(), &value, sizeof(value)) == ESP_OK);
  }
  const int floor_entries = available();
  assert(floor_entries <= 88 && floor_entries >= 85);
  PagePreferences rotating;
  rotating.load();
  size_t erases = seed.erase_count;
  for (uint32_t i = 0; i != 600; ++i) {
    save(rotating, i % 2 ? v8a : v8b, i);
    assert(status(rotating, "stored"));
    // Also replace a neighbouring preference so reclaimable entries spread across pages.
    const int key = static_cast<int>(i % 23);
    const auto name = "fixture_" + std::to_string(key);
    assert(nvs_set_blob(handle, name.c_str(), &key, sizeof(key)) == ESP_OK);
  }
  assert(seed.erase_count > erases);
  boot(seed);
  PagePreferences after;
  after.load();
  assert(status(after, "stored") && raw(after.settings()).bytes == raw(v8a).bytes);
  for (int key = 0; key != 23; ++key) {
    const auto name = "fixture_" + std::to_string(key);
    int stored = -1;
    size_t size = sizeof(stored);
    assert(nvs_get_blob(handle, name.c_str(), &stored, &size) == ESP_OK && stored == key);
  }
  std::printf("v8: %zu interruptions, %zu without a usable record; 600 replacements at %d available entries, %zu erases\n",
              scenarios, missing, floor_entries, seed.erase_count - erases);
  std::fflush(stdout);
}

int main() {
  SmartSettings legacy, first, second;
  legacy.clock_24h = 1;
  legacy.page_mask = ALL_PAGES_V2;
  legacy.rotation_mask = ALL_PAGES_V2 & ~INFO_MASK;
  legacy.order = migrate_legacy_order({0, 1, 9, 2, 3, 4, 5, 6, 7, 8});
  legacy.infra_modes.fill(0);
  first = legacy;
  first.layouts[0] = SENSOR_MODERN;
  second = first;
  second.layouts[1] = SENSOR_DETAILED;
  NorPartition seed;
  boot(seed);
  PagePreferences prefs;
  prefs.load();
  save(prefs, legacy, 0);
  assert(status(prefs, "stored"));
  bool reclaimed = false;
  size_t missing = 0;
  size_t scenarios = verify_cuts(seed, legacy, first, reclaimed, missing);
  boot(seed);
  PagePreferences initial;
  initial.load();
  save(initial, first, 0);
  scenarios += verify_cuts(seed, first, second, reclaimed, missing);
  scenarios += verify_cuts(seed, first, legacy, reclaimed, missing);

  // Keep 23 other keys live and rotate writes until the first page reclamation.
  boot(seed);
  nvs_handle_t handle;
  assert(nvs_open("esphome", NVS_READWRITE, &handle) == ESP_OK);
  for (int key = 0; key != 23; ++key) {
    const auto name = "fixture_" + std::to_string(key);
    assert(nvs_set_blob(handle, name.c_str(), &key, sizeof(key)) == ESP_OK);
  }
  PagePreferences rotating;
  rotating.load();
  for (size_t i = 0; i != 160 && !reclaimed; ++i) {
    const auto old = rotating.settings();
    const auto next = i % 2 ? first : second;
    auto previous = seed;
    const auto erases = seed.erase_count;
    save(rotating, next, i);
    assert(status(rotating, "stored"));
    if (seed.erase_count > erases) scenarios += verify_cuts(previous, old, next, reclaimed, missing, true);
  }
  assert(reclaimed);
  boot(seed);
  PagePreferences writer;
  writer.load();
  const auto next = writer.settings().layouts == first.layouts ? second : first;
  const auto interval = PagePreferences::WRITE_INTERVAL_MS;
  fail_commit = true;
  save(writer, next, 0);
  assert(status(writer, "error"));
  auto attempts = writes;
  writer.tick(interval - 1);
  assert(writes == attempts);
  fail_commit = false;
  fail_readback = true;
  writer.tick(interval);
  assert(writes == ++attempts && status(writer, "error"));
  writer.tick(2 * interval - 1);
  assert(writes == attempts);
  fail_readback = false;
  writer.tick(2 * interval);
  assert(writes == ++attempts && status(writer, "stored"));

  // Install length/CRC failures only into the isolated partition, then restore the external record.
  auto invalid = raw(next);
  invalid.bytes[20] ^= 1;
  assert(nvs_set_blob(handle, PagePreferences::KEY, invalid.bytes.data(), invalid.size) == ESP_OK);
  for (const size_t bad_size : {size_t{61}, size_t{32}}) {
    assert(nvs_set_blob(handle, PagePreferences::KEY, invalid.bytes.data(), bad_size) == ESP_OK);
    for (int restart = 0; restart != 2; ++restart) {
      boot(seed);
      PagePreferences bad;
      bad.load();
      assert(status(bad, "error") && raw(bad.settings()).bytes == raw(SmartSettings{}).bytes);
      const auto count = writes;
      bad.tick(4 * interval);
      assert(writes == count);
    }
  }
  SmartSettings backup;
  const auto snapshot = raw(next);
  assert(smart_wire::decode(snapshot.bytes.data(), snapshot.size, backup));
  PagePreferences recovered;
  recovered.load();
  // Restoring an external snapshot of defaults must repair the bad record even
  // when its canonical encoding matches the settings already shown in RAM.
  const auto defaults = raw(SmartSettings{});
  SmartSettings default_backup;
  assert(smart_wire::decode(defaults.bytes.data(), defaults.size, default_backup));
  assert(recovered.update(default_backup, 0, true));
  recovered.flush(0);
  assert(status(recovered, "stored"));
  boot(seed);
  recovered.load();
  assert(status(recovered, "stored") && raw(recovered.settings()).bytes == defaults.bytes);
  save(recovered, backup, 0);
  boot(seed);
  PagePreferences restored;
  restored.load();
  assert(status(restored, "stored") && raw(restored.settings()).bytes == snapshot.bytes);
  // Measured with the 70 B V5 record (the 61 B record gave 84 scenarios and 4 without a record).
  assert(scenarios == 88 && missing == 3);
  v8_cases();
  std::printf("%zu simulated interruptions, including page reclamation, %zu without a usable record\n",
              scenarios, missing);
  storage.reset();
}
