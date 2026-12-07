"""Native ucode does not hoist functions: a body that calls a function declared further down
fails at run time with "is not a function". The Node shim used by host tests does hoist, so
check the order statically."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECL = re.compile(r"^(?:export )?function (\w+)\(", re.M)


def test_top_level_functions_are_declared_before_use():
    sources = sorted((ROOT / "integrations").rglob("*.uc"))
    assert sources
    problems = []
    for path in sources:
        text = re.sub(r"^\s*//.*$", "", path.read_text(encoding="utf-8"), flags=re.M)
        for decl in DECL.finditer(text):
            name = decl.group(1)
            early = re.search(rf"(?<![.\w]){name}\(", text[:decl.start()])
            if early:
                line = text.count("\n", 0, early.start()) + 1
                problems.append(f"{path.relative_to(ROOT)}:{line} calls {name} before it is declared")
    assert not problems, "\n".join(problems)
