"""Exercise pinned IDF NVS storage on a synthetic NOR partition, without ESP hardware."""
import json
from pathlib import Path
import subprocess

import pytest

from test_v030 import ROOT


def test_pinned_idf_nvs_replacement_and_reopen(tmp_path):
    description = ROOT / ".esphome/build/cgdn1-prod-mqtt/build/project_description.json"
    if not description.exists():
        pytest.skip("pinned MQTT build metadata unavailable")
    idf = Path(json.loads(description.read_text())["idf_path"])
    nvs = idf / "components/nvs_flash"
    sources = ["nvs_storage", "nvs_page", "nvs_pagemanager", "nvs_types", "nvs_item_hash_list"]
    if idf.name != "5.5.6" or not (nvs / "src/nvs_storage.cpp").exists():
        pytest.skip("pinned ESP-IDF 5.5.6 sources unavailable")

    # Platform shims only. The NVS core is compiled unchanged.
    (tmp_path / "bsd").mkdir()
    (tmp_path / "bsd/string.h").write_text(r"""
#pragma once
#include <cstring>
inline size_t strlcpy(char *out, const char *in, size_t capacity) {
  const size_t len = strlen(in);
  if (capacity) {
    const size_t written = len < capacity - 1 ? len : capacity - 1;
    memcpy(out, in, written);
    out[written] = 0;
  }
  return len;
}
""")
    (tmp_path / "esp_log.h").write_text("""
#pragma once
#define ESP_LOGE(...)
#define ESP_LOGW(...)
#define ESP_LOGI(...)
#define ESP_LOGD(...)
#define ESP_LOGV(...)
#define ESP_LOG_BUFFER_HEXDUMP(...)
#define ESP_LOG_BUFFER_HEX_LEVEL(...)
""")
    (tmp_path / "esp_partition.h").write_text("#pragma once\n")
    (tmp_path / "spi_flash_mmap.h").write_text(
        "#pragma once\n#define SPI_FLASH_SEC_SIZE 4096\n#define ESP_ERR_FLASH_OP_FAIL (ESP_ERR_FLASH_BASE + 1)\n"
    )
    (tmp_path / "esp_heap_caps.h").write_text("#pragma once\n")
    (tmp_path / "sdkconfig.h").write_text("#pragma once\n")
    (tmp_path / "esp_rom_crc.h").write_text(r"""
#pragma once
#include <cstdint>
inline uint32_t esp_rom_crc32_le(uint32_t crc, const uint8_t *data, uint32_t length) {
  crc = ~crc;
  while (length--) {
    crc ^= *data++;
    for (int bit = 0; bit != 8; ++bit)
      crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320u : 0);
  }
  return ~crc;
}
""")
    executable = tmp_path / "nvs_recovery.exe"
    includes = [tmp_path, nvs / "src", nvs / "include", nvs / "private_include",
                idf / "components/esp_common/include", ROOT / "components/cgdn1_display"]
    subprocess.run(
        ["g++", "-std=c++20", "-DLINUX_TARGET=1", "-DNO_DEBUG_STORAGE",
         *(f"-I{path}" for path in includes),
         *(str(nvs / "src" / f"{name}.cpp") for name in sources),
         str(ROOT / "tests/fixtures/idf_preference_recovery.cpp"), "-o", str(executable)],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
