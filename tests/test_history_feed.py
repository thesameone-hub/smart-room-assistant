"""The firmware record ring, compiled as shipped, feeding the shipped Router recorder."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parent.parent
GXX = shutil.which("g++")
NODE = shutil.which("node")

PROGRAM = r"""
#include <cassert>
#include <cstdio>
#include "history_log.h"
using cgdn1_advisor::HistoryLog;
int main() {
  HistoryLog log;
  auto emit = [&](uint32_t now_ms) {
    auto text = log.payload(1763000000u + now_ms / 1000u, now_ms, 1320, 420, 4294967295u);
    assert(text.size() <= 512);
    std::puts(text.c_str());
  };
  emit(1000);                                                     // empty ring
  for (int i = 0; i < 5; i++) log.push(HistoryLog::RULE, 3, 1, 0, 2000);  // more than three per minute
  emit(60000);
  emit(120000);                                                   // unchanged ring replays
  for (int i = 0; i < 40; i++) log.push(HistoryLog::RULE, 255, 255, 255, 130000);  // overflow
  emit(180000);
  emit(130000u + 90000000u);                                      // records older than a day are omitted
  HistoryLog worst;
  for (int i = 0; i < 100; i++) worst.push(255, 255, 255, 255, 0);
  const auto big = worst.payload(4294967295u, 86000000u, 1439, 1439, 4294967295u);
  assert(big.size() <= 512 && big.back() == '}');
}
"""

CHECK = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path");
const [root, dir] = process.argv.slice(2);
const store = require(path.join(root, "tests/fixtures/ucode-shim.cjs"))
  .load(path.join(root, "integrations/dashboard/router/history_store.uc"));
const lines = fs.readFileSync(0, "utf8").trim().split(/\r?\n/).map(JSON.parse);
assert.deepEqual(lines.map(v => v.r.length > 0), [false, true, true, true, false]);
for (const v of lines) {
  assert.equal(Object.keys(v).length, 6);
  store.recorder(dir, 90)("history_log", v.ts, v);
}
const events = lines.flatMap(v => store.list_days(dir)).filter((d, i, a) => a.indexOf(d) === i)
  .flatMap(day => store.load_day(dir, day).events);
const rules = events.filter(e => e[1] === "rule"), gaps = events.filter(e => e[1] === "gap");
const delivered = new Set(rules.map(e => e[2][3]));
assert.equal(delivered.size, rules.length);
const missing = gaps.reduce((s, e) => s + (e[2][1] || 0), 0);
assert.equal(rules.length + missing, 45);      // every record is either stored or counted as lost
assert.ok(missing > 0);
"""


@pytest.mark.skipif(not (GXX and NODE), reason="g++ and node are required")
def test_device_ring_accounts_for_every_record(tmp_path):
    source = tmp_path / "feed.cpp"
    source.write_text(PROGRAM, encoding="utf-8")
    binary = tmp_path / "feed.exe"
    subprocess.run([GXX, "-std=c++17", "-I", str(ROOT / "components/cgdn1_advisor"), str(source), "-o", str(binary)],
                   check=True, capture_output=True, text=True)
    produced = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout
    script = tmp_path / "check.js"
    script.write_text(CHECK, encoding="utf-8")
    store = tmp_path / "store"
    store.mkdir()
    run = subprocess.run([NODE, str(script), str(ROOT), str(store)], input=produced, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
