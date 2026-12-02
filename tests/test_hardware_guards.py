"""Hardware safety guard tests (GPIO23 hold release, low-battery policy, opt-in I2C bus recovery)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BOOT_DIR = ROOT / "components" / "cgdn1_boot"
TOUCH_DIR = ROOT / "components" / "cgdn1_touch"


def test_gpio23_hold_release_paths_present():
    src = (BOOT_DIR / "cgdn1_boot.cpp").read_text(encoding="utf-8")
    assert "drive_high(GPIO_NUM_23);" in src
    assert "drive_high(GPIO_NUM_13);" in src
    assert "drive_high(GPIO_NUM_18);" in src

    lines = src.splitlines()
    for idx, line in enumerate(lines):
        if "gpio_set_level(GPIO_NUM_23, 0)" in line:
            window = "\n".join(lines[max(0, idx - 3) : idx])
            assert "gpio_hold_dis(GPIO_NUM_23)" in window, (
                f"gpio_set_level(GPIO_NUM_23, 0) at line {idx + 1} missing preceding gpio_hold_dis(GPIO_NUM_23)"
            )

    boot_other = src[src.index("bool Cgdn1Boot::boot_other_slot()") : src.index("void Cgdn1Boot::on_shutdown()")]
    assert "gpio_hold_dis(GPIO_NUM_23)" in boot_other
    assert boot_other.index("gpio_hold_dis(GPIO_NUM_23)") < boot_other.index("App.safe_reboot()")

    shutdown = src[src.index("void Cgdn1Boot::on_shutdown()") : src.index("void Cgdn1Boot::power_loop_()")]
    assert "esp_ota_get_boot_partition()" in shutdown
    assert "gpio_hold_dis(GPIO_NUM_23)" in shutdown


def test_experimental_bus_recoveries_are_opt_in_and_no_status_first():
    boot_src = (BOOT_DIR / "cgdn1_boot.cpp").read_text(encoding="utf-8")
    touch_src = (TOUCH_DIR / "cgdn1_touch.cpp").read_text(encoding="utf-8")
    assert "CGDN1_SENSOR_BUS_RECOVERY" in boot_src
    assert "CGDN1_TOUCH_BUS_RECOVERY" in touch_src
    assert "status_first" not in touch_src


def test_battery_and_bus_guard_cpp_unit_tests(tmp_path):
    cxx = shutil.which("g++") or shutil.which("clang++") or shutil.which("c++")
    if not cxx:
        pytest.skip("no host C++ compiler (g++/clang++/c++) on PATH for native battery_guard/bus_guard harness")
    harness = tmp_path / "test_hw_guards.cpp"
    harness.write_text(
        """
#include <cassert>
#include "battery_guard.h"
#include "bus_guard.h"

int main() {
  // Startup battery checks
  assert(!cgdn1_battery::should_refuse_startup(true, 3100, true));
  assert(cgdn1_battery::should_refuse_startup(false, 4100, true));
  assert(cgdn1_battery::should_refuse_startup(false, 3350, false));
  assert(!cgdn1_battery::should_refuse_startup(false, 3400, false));
  assert(!cgdn1_battery::should_refuse_startup(false, 2000, false));

  // Runtime monitor hysteresis (3 consecutive < 3300 mV on battery)
  cgdn1_battery::Monitor mon;
  assert(mon.sample(false, 3250, true) == cgdn1_battery::Action::OK);
  assert(mon.sample(false, 3240, true) == cgdn1_battery::Action::OK);
  assert(mon.sample(false, 3230, false) == cgdn1_battery::Action::WARN_ONLY);
  assert(mon.sample(false, 3220, true) == cgdn1_battery::Action::SHUTDOWN);
  assert(mon.sample(true, 3100, true) == cgdn1_battery::Action::OK);
  assert(mon.low_streak() == 0);
  assert(mon.sample(false, 3200, true) == cgdn1_battery::Action::OK);
  assert(mon.sample(false, 2400, true) == cgdn1_battery::Action::OK);
  assert(mon.low_streak() == 0);

  // Sensor bus guard
  cgdn1_bus::SensorBusGuard sbg(1000, 500);
  assert(!sbg.poll_reset_needed(0));
  sbg.note_activity(200);
  assert(!sbg.poll_reset_needed(1199));
  assert(sbg.poll_reset_needed(1200));
  assert(sbg.reset_count() == 1);
  assert(!sbg.poll_reset_needed(1699));
  assert(sbg.poll_reset_needed(1700));
  assert(sbg.reset_count() == 2);

  // Touch bus reset policy
  cgdn1_bus::TouchBusResetPolicy tpol;
  assert(!tpol.should_reset(0));
  assert(!tpol.should_reset(7));
  assert(tpol.should_reset(8));
  assert(!tpol.should_reset(9));
  assert(!tpol.should_reset(37));
  assert(tpol.should_reset(38));
  return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / ("test_hw_guards.exe" if sys.platform == "win32" else "test_hw_guards")
    subprocess.run([cxx, "-std=c++17", "-Wall", "-Wextra", f"-I{BOOT_DIR}", str(harness), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
