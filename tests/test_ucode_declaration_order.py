"""Native ucode does not hoist functions: a body that calls a function declared further down
fails at run time with "is not a function". The Node shim used by host tests does hoist, so
check the order statically."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECL = re.compile(r"^(?:export )?function (\w+)\(", re.M)
TOP_VAR = re.compile(r"^(?:export )?(?:const|let) ([A-Za-z_]\w*)", re.M)


def _strip_comments_and_strings(text):
    text = re.sub(r"//.*", "", text)
    return re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", " ", text)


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
        # Also catch functions referencing top-level const/let variables declared further down.
        cleaned = _strip_comments_and_strings(path.read_text(encoding="utf-8"))
        for var in TOP_VAR.finditer(cleaned):
            vname = var.group(1)
            early_lines = cleaned[:var.start()].splitlines()
            depth = 0
            in_fn_params = set()
            for idx, line in enumerate(early_lines, 1):
                if depth == 0:
                    m = re.match(r"^(?:export )?function \w+\(([^)]*)\)", line)
                    if m:
                        in_fn_params = {p.strip() for p in m.group(1).split(",") if p.strip()}
                if depth > 0 and vname not in in_fn_params:
                    for lm in re.finditer(r"\b(?:const|let)\s+([A-Za-z_]\w*)", line):
                        in_fn_params.add(lm.group(1))
                    no_props = re.sub(r"\.\w+", "", re.sub(r"\b\w+\s*:", "", line))
                    if vname not in in_fn_params and re.search(rf"\b{vname}\b", no_props):
                        problems.append(f"{path.relative_to(ROOT)}:{idx} references {vname} before declaration")
                depth += line.count("{") - line.count("}")
                if depth <= 0:
                    depth = 0
                    in_fn_params = set()
    assert not problems, "\n".join(problems)
