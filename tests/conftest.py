import os
import sys

import pytest

# GitHub Actions sets CI=true. There a missing build output or tool is a failure, not a skip:
# a renamed ESPHome build path would otherwise turn the image checks off without anyone noticing.
IN_CI = os.environ.get("CI") == "true"

# The only skips CI accepts: inputs that cannot be distributed with the repository.
CI_ALLOWED_SKIPS = (
    "CGDN1_STOCK_IMAGE not set",
    # Upgrade rehearsals against revisions from the maintainer's private history.
    "unavailable in this checkout",
    # Linux-only OTA tool; CI runs on Linux, so this only applies to a local Windows rehearsal.
    *(("SIOCOUTQ",) if sys.platform == "win32" else ()),
)


def require(ok, reason):
    """Skip locally, fail in CI, when a build output or tool a test needs is missing."""
    if ok:
        return
    if IN_CI:
        pytest.fail(f"{reason} (required in CI)")
    pytest.skip(reason)
def pytest_addoption(parser):
    parser.addoption("--public-profile", action="append", choices=("standalone", "connected"),
                     help="Production profile(s) built for the image/link gate. Defaults to both.")


PUBLIC_PROFILES = {
    "standalone": "cgdn1_prod.yaml",
    "connected": "cgdn1_prod_mqtt.yaml",
}


def pytest_generate_tests(metafunc):
    if "public_build" in metafunc.fixturenames:
        profiles = metafunc.config.getoption("--public-profile") or PUBLIC_PROFILES
        metafunc.parametrize("public_build", tuple(dict.fromkeys(profiles)), indirect=True,
                             scope="session")


@pytest.fixture(scope="session")
def public_build(request):
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    yaml_name = PUBLIC_PROFILES[request.param]
    data_dir = Path(os.environ.get("ESPHOME_DATA_DIR") or root / ".esphome").resolve()
    storage = data_dir / "storage" / f"{yaml_name}.json"
    instruction = f"run esphome compile {yaml_name} in this checkout first"
    require(storage.is_file(), f"{storage} missing; {instruction}")
    build = Path(json.loads(storage.read_text(encoding="utf-8"))["build_path"])
    build = (root / build).resolve()
    assert build.is_relative_to(root), f"{yaml_name} build points outside this checkout"
    idf = build / "build"
    project_file = idf / "project_description.json"
    require(project_file.is_file(), f"{project_file} missing; {instruction}")
    project = json.loads(project_file.read_text(encoding="utf-8"))
    assert Path(project["build_dir"]).resolve() == idf, f"{yaml_name} IDF metadata refers to another build"
    project_elf = idf / project["app_elf"]
    outputs = {
        "image": idf / "firmware.ota.bin",
        "elf": project_elf,
        "map": project_elf.with_suffix(".map"),
        "sdkconfig": build / project["config_file"],
        "partitions": build / "partitions.csv",
        "cmake_cache": idf / "CMakeCache.txt",
    }
    for kind, path in outputs.items():
        assert path.resolve().is_relative_to(build) and path.is_file(), f"{kind} missing or unsafe; {instruction}"
    return outputs


def _fail_unexpected_skip(report):
    """Turn any other skip into a failure in CI, including bare pytest.skip and importorskip."""
    if not (IN_CI and report.skipped) or hasattr(report, "wasxfail"):
        return
    reason = report.longrepr[-1] if isinstance(report.longrepr, tuple) else str(report.longrepr)
    if not any(allowed in reason for allowed in CI_ALLOWED_SKIPS):
        report.outcome = "failed"
        report.longrepr = f"skipped in CI, so a gate did not run: {reason}"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    _fail_unexpected_skip(outcome.get_result())


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    outcome = yield
    _fail_unexpected_skip(outcome.get_result())
