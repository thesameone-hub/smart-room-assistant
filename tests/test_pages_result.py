"""Host C++ and Router expansion tests for components/cgdn1_mqtt/pages_result.h."""
import json
import re
import shutil
import subprocess

import pytest

from test_v030 import ROOT, compile_cpp

PAGES_OPS = (
    "read_pages",
    "pages",
    "smart_pages",
    "show_page",
    "rotation",
    "protection",
    "clock",
    "reset_pages",
)

EXPECTED_VERBOSE_KEYS = {
    "v", "ts", "id", "op", "status",
    "page", "home", "visible", "rotate", "return_minutes", "order",
    "style", "fields", "row", "battery", "format24", "rotation_on",
    "seconds", "shift", "dim", "sensors", "effective", "p_mode",
    "storage", "night", "reason", "dismissed", "snoozed_pages",
}

CPP_HARNESS = r'''
#include <cassert>
#include <cstdio>
#include <iostream>
#include <string>
#include "pages_result.h"

using namespace cgdn1_mqtt;

static PagesResultFields worst_case(const char *op, const char *status) {
  PagesResultFields f;
  f.ts = 4294967295u;
  f.id = "0123456789abcdef0123456789abcdef";
  f.op = op;
  f.status = status;
  f.page = 19;
  f.home = 17;
  f.visible = 262143u;
  f.rotate = 262143u;
  f.return_minutes = 15;
  f.order = "019234567abcdefgh8";
  f.style = 3;
  f.fields = 31;
  f.row = 3;
  f.battery = 2;
  f.format24 = false;
  f.rotation_on = false;
  f.seconds = 300;
  f.shift = 120;
  f.dim = 60;
  f.sensors = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
  f.effective = 262143u;
  f.p_mode = 4;
  f.storage = "defaults";
  f.night = false;
  f.reason = "ddddddddddddd";
  f.dismissed = 1048575u;
  f.snoozed_pages = 1048575u;
  return f;
}

int main() {
  const char *ops[] = {"read_pages", "pages", "smart_pages", "show_page",
                       "rotation", "protection", "clock", "reset_pages"};
  for (const char *op : ops) {
    const std::string raw = format_pages_result(worst_case(op, "blocked"));
    assert(raw.size() <= PAGES_RESULT_MAX_BYTES);
    std::cout << "WORST\t" << op << '\t' << raw << '\n';
  }

  // Typical read_pages payload must stay <= 470 B.
  PagesResultFields typ = worst_case("read_pages", "applied");
  typ.ts = 1796572862u;
  typ.page = 7;
  typ.home = 0;
  typ.visible = 131067u;
  typ.rotate = 130811u;
  typ.return_minutes = 2;
  typ.style = 0;
  typ.row = 0;
  typ.battery = 0;
  typ.rotation_on = true;
  typ.seconds = 60;
  typ.shift = 20;
  typ.dim = 35;
  typ.effective = 34715u;
  typ.p_mode = 1;
  typ.storage = "stored";
  typ.dismissed = 0;
  typ.snoozed_pages = 0;
  const std::string typ_raw = format_pages_result(typ);
  assert(typ_raw.size() <= 470);
  std::cout << "TYPICAL\tread_pages\t" << typ_raw << '\n';

  // Exaggerated model (18-char reason, replayed_or_busy, seconds=3600, return_minutes=60).
  PagesResultFields exag = worst_case("restore_dismissed", "replayed_or_busy");
  exag.return_minutes = 60;
  exag.style = 8;
  exag.row = 8;
  exag.battery = 8;
  exag.seconds = 3600;
  exag.reason = "xxxxxxxxxxxxxxxxxx";
  const std::string exag_raw = format_pages_result(exag);
  assert(exag_raw.size() <= PAGES_RESULT_MAX_BYTES);
  std::cout << "EXAG\trestore_dismissed\t" << exag_raw << '\n';

  // Escaping sanity check.
  PagesResultFields esc = typ;
  esc.reason = "a\"b\\c\n";
  const std::string esc_raw = format_pages_result(esc);
  std::cout << "ESC\tread_pages\t" << esc_raw << '\n';
  return 0;
}
'''


def _expand_in_router(tmp_path, payloads):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to run ucode-shim.cjs")
    src = (ROOT / "integrations/dashboard/router/control.uc").read_text(encoding="utf-8")
    assert "const ack = expand_pages_result(raw_ack);" in src
    assert "expand_pages_result(json(cached))" in src
    match = re.search(
        r"(const PAGES_COMPACT_MAP\s*=\s*\{.*?\};\s*export function expand_pages_result\(ack\)\s*\{.*?\r?\n\})",
        src,
        re.DOTALL,
    )
    assert match, "PAGES_COMPACT_MAP / expand_pages_result not found in control.uc"
    snippet = tmp_path / "expand_pages.uc"
    snippet.write_text(match.group(1) + "\n", encoding="utf-8")
    script = (
        "const [shim, ctl] = process.argv.slice(1);"
        "const mod = require(shim).load(ctl);"
        "const items = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));"
        "console.log(JSON.stringify(items.map(x => mod.expand_pages_result(x))));"
    )
    run = subprocess.run(
        [node, "-e", script, str(ROOT / "tests/fixtures/ucode-shim.cjs"), str(snippet)],
        input=json.dumps(payloads),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(run.stdout)


def test_pages_result_builder_sizes_and_json_validity(tmp_path):
    out = compile_cpp(tmp_path, CPP_HARNESS, ROOT / "components/cgdn1_mqtt")
    rows = [line.split("\t", 2) for line in out.splitlines() if line]
    by_tag = {}
    for tag, op, raw in rows:
        data = json.loads(raw)
        assert data["v"] == 1
        assert data["op"] == op
        if tag in ("WORST", "EXAG"):
            assert len(raw.encode("utf-8")) <= 512, f"{tag}/{op} is {len(raw.encode('utf-8'))} B"
        if tag == "TYPICAL":
            assert len(raw.encode("utf-8")) <= 470, f"typical is {len(raw.encode('utf-8'))} B"
        if tag == "ESC":
            assert data["rs"] == 'a"b\\c\n'
        by_tag[(tag, op)] = data
    assert {op for tag, op in by_tag if tag == "WORST"} == set(PAGES_OPS)


def test_router_expands_compact_and_preserves_legacy_verbose(tmp_path):
    out = compile_cpp(tmp_path, CPP_HARNESS, ROOT / "components/cgdn1_mqtt")
    rows = {
        (tag, op): json.loads(raw)
        for tag, op, raw in (line.split("\t", 2) for line in out.splitlines() if line)
    }
    compact_worst = rows[("WORST", "smart_pages")]
    compact_typ = rows[("TYPICAL", "read_pages")]
    legacy_v090 = {
        "v": 1, "ts": 1796572862, "id": "0" * 32, "op": "read_pages", "status": "applied",
        "page": 0, "home": 0, "visible": 131071, "rotate": 130815, "return_minutes": 2,
        "order": "019234567abcdefgh8", "style": 0, "fields": 31, "row": 0, "battery": 0,
        "format24": False, "rotation_on": True, "seconds": 60, "shift": 20, "dim": 25,
        "sensors": "0" * 84, "effective": 131071, "p_mode": 3, "storage": "stored",
        "night": False, "reason": "aaaaaaaaaaaaa",
    }
    non_pages = {
        "v": 1, "ts": 1796572862, "id": "0" * 32, "op": "restore_dismissed",
        "status": "applied", "dismissed": 0,
    }

    exp_worst, exp_typ, exp_legacy, exp_non_pages = _expand_in_router(
        tmp_path, [compact_worst, compact_typ, legacy_v090, non_pages]
    )

    assert set(exp_worst) == EXPECTED_VERBOSE_KEYS
    assert exp_worst["ts"] == 4294967295
    assert exp_worst["page"] == 19 and exp_worst["home"] == 17
    assert exp_worst["visible"] == 262143 and exp_worst["rotate"] == 262143
    assert exp_worst["return_minutes"] == 15
    assert exp_worst["order"] == "019234567abcdefgh8"
    assert exp_worst["style"] == 3 and exp_worst["fields"] == 31
    assert exp_worst["row"] == 3 and exp_worst["battery"] == 2
    assert exp_worst["format24"] is False and exp_worst["rotation_on"] is False
    assert exp_worst["seconds"] == 300 and exp_worst["shift"] == 120 and exp_worst["dim"] == 60
    assert exp_worst["sensors"] == "f" * 84
    assert exp_worst["effective"] == 262143 and exp_worst["p_mode"] == 4
    assert exp_worst["storage"] == "defaults" and exp_worst["night"] is False
    assert exp_worst["reason"] == "ddddddddddddd"
    assert exp_worst["dismissed"] == 1048575 and exp_worst["snoozed_pages"] == 1048575

    assert set(exp_typ) == EXPECTED_VERBOSE_KEYS
    assert exp_typ["rotation_on"] is True and exp_typ["dismissed"] == 0 and exp_typ["snoozed_pages"] == 0
    assert exp_legacy == legacy_v090
    assert exp_non_pages == non_pages
