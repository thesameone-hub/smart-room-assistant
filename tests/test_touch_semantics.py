"""Touch semantics: swipes-only navigation; taps never navigate (Next/Previous fall back to default)."""
from __future__ import annotations

import shutil

from test_v030 import ROOT, compile_cpp

PROD = (ROOT / "cgdn1_prod.yaml").read_text(encoding="utf-8")


def test_assistant_hint_and_tap_fallback_rules(tmp_path):
    components = tmp_path / "esphome/components"
    for name in ("cgdn1_advisor", "cgdn1_display"):
        shutil.copytree(ROOT / "components" / name, components / name, ignore=shutil.ignore_patterns("__pycache__"))
    out = compile_cpp(tmp_path, r'''
#include <cassert>
#include <iostream>
#include "esphome/components/cgdn1_display/smart_pages.h"
#include "esphome/components/cgdn1_display/assistant_copy.h"
using namespace esphome::cgdn1_display;
int main() {
  SmartNavigation nav;
  using Tap = SmartNavigation::Tap;
  std::cout << nav.position_of(Tap::Snooze) << nav.position_of(Tap::Context) << nav.position_of(Tap::Dismiss) << '\n';
  std::cout << assistant_hint(false, nav.position_of(Tap::Snooze)) << '|' << assistant_hint(true, 2) << '|'
            << assistant_hint(false, 0) << '|' << assistant_hint(false, -1) << "|\n";
  // Remap: snooze moves to the left.
  nav.configure_taps(static_cast<int>(Tap::Snooze), static_cast<int>(Tap::Context), static_cast<int>(Tap::Dismiss));
  std::cout << assistant_hint(false, nav.position_of(Tap::Snooze)) << '\n';
  // Legacy Next/Previous wire values are preserved by tap() but fall back to position defaults in effective_tap().
  assert(nav.configure_taps(static_cast<int>(Tap::Next), static_cast<int>(Tap::Previous), static_cast<int>(Tap::Next)));
  assert(nav.tap(0) == Tap::Next && nav.tap(1) == Tap::Previous && nav.tap(2) == Tap::Next);
  assert(nav.effective_tap(0) == Tap::Dismiss && nav.effective_tap(1) == Tap::Context && nav.effective_tap(2) == Tap::Snooze);
  assert(nav.position_of(Tap::Snooze) == 2);
  // No position mapped to Snooze: hint becomes empty.
  nav.configure_taps(static_cast<int>(Tap::Dismiss), static_cast<int>(Tap::Context), static_cast<int>(Tap::Dismiss));
  std::cout << '[' << assistant_hint(false, nav.position_of(Tap::Snooze)) << "]\n";
  return 0;
}
''', tmp_path)
    lines = out.splitlines()
    assert lines[0] == "210"
    assert lines[1] == "Tap right: snooze|Snoozed|Tap left: snooze||"
    assert lines[2] == "Tap left: snooze"
    assert lines[3] == "[]"


def test_notification_labels_and_swipes_only_rule():
    # Advice popup: left dismiss, right 30-minute snooze, and only the snooze acknowledges the advice.
    assert 'TAP_LEFT] = "Dismiss";\n            m.labels[cgdn1_notify::TAP_RIGHT] = "Snooze 30m";' in PROD
    assert 'o.id == "advisory" && o.response == "tap_right"' in PROD
    # Reminders: dismiss and the five-minute snooze only; nothing is advertised for the centre.
    assert "TAP_CENTRE" not in PROD
    assert 'TAP_RIGHT] = "Snooze 5m";' in PROD
    # The advice page snoozes the advice only through the mapped Snooze tap, never through Context.
    assert "action == Tap::Snooze && page == ASSISTANT_PAGE" in PROD
    assert "if (page == ASSISTANT_PAGE) {\n          id(advisor_engine).acknowledge" not in PROD
    # Taps must never navigate via Next/Previous.
    assert "action == Tap::Next" not in PROD
    assert "action == Tap::Previous" not in PROD
    assert "nav.effective_tap(pos)" in PROD
