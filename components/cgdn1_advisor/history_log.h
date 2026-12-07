#pragma once

#include <array>
#include <cstdint>
#include <cstdio>
#include <string>

namespace cgdn1_advisor {

// Automation and profile events for Router history. The ring is republished in full every
// minute, so a missed publication loses nothing. Sequence numbers are contiguous within one
// boot, which lets the receiver count what overflowed. RAM only; a restart clears the ring.
struct HistoryRecord {
  uint32_t seq{0}, at_ms{0};
  uint8_t kind{0}, a{0}, b{0}, c{0};
};

class HistoryLog {
 public:
  static constexpr uint32_t SIZE = 16;
  static constexpr uint8_t RULE = 1;     // a = rule id, b = outcome, c = action
  static constexpr uint8_t PROFILE = 2;  // a = profile slot, b = 1 manual / 2 rule, c = failed fields
  static constexpr uint32_t MAX_AGE_S = 82800;

  void push(uint8_t kind, uint8_t a, uint8_t b, uint8_t c, uint32_t now_ms) {
    records_[(next_ - 1) % SIZE] = {next_, now_ms, kind, a, b, c};
    next_++;
  }

  uint32_t boot(uint32_t seed) {
    if (!boot_) boot_ = seed ? seed : 1;
    return boot_;
  }

  // Newest records that fit within the limit, written oldest first. Records older than a
  // day are left out; the receiver has had more than a thousand chances to take them.
  std::string payload(uint32_t epoch, uint32_t now_ms, int night_start, int night_end,
                      uint32_t seed, size_t limit = 512) {
    char head[128];
    std::snprintf(head, sizeof(head), "{\"v\":1,\"ts\":%lu,\"boot\":%lu,\"next\":%lu,\"night\":[%d,%d],\"r\":[",
                  static_cast<unsigned long>(epoch), static_cast<unsigned long>(boot(seed)),
                  static_cast<unsigned long>(next_), night_start, night_end);
    std::string rows;
    const std::string prefix(head);
    for (uint32_t back = 1; back <= SIZE && back < next_; back++) {
      const auto &r = records_[(next_ - 1 - back) % SIZE];
      const uint32_t age = (now_ms - r.at_ms) / 1000u;  // unsigned arithmetic survives the millis() wrap
      if (age > MAX_AGE_S) break;
      char row[64];
      std::snprintf(row, sizeof(row), "[%lu,%u,%u,%u,%u,%lu]", static_cast<unsigned long>(r.seq), r.kind, r.a,
                    r.b, r.c, static_cast<unsigned long>(age));
      const std::string next_rows = rows.empty() ? std::string(row) : std::string(row) + "," + rows;
      if (prefix.size() + next_rows.size() + 2 > limit) break;
      rows = next_rows;
    }
    return prefix + rows + "]}";
  }

 private:
  std::array<HistoryRecord, SIZE> records_{};
  uint32_t next_{1};
  uint32_t boot_{0};
};

}  // namespace cgdn1_advisor
