"""The `klt` release for layout and signoff is pinned once, at `klt.pin` in
layout/toolchain.json, and the three scripts that run klt read it there:
layout/pa/generate.sh, layout/pa/check-connectivity.sh and
scripts/check-ci.sh (issue #345; the sim side is `sim_resolve_klt`).

No klt, PDK or network is needed. Each script runs from a scratch tree that
holds the script and the files it reads before it first calls klt, with
layout/toolchain.json set by the test, and `uvx` is a stub that records its
argv, prints a version line and exits with a status the test chooses.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOLCHAIN = "layout/toolchain.json"
LAYOUT_SCRIPTS = ["layout/pa/generate.sh", "layout/pa/check-connectivity.sh"]
SCRIPTS = LAYOUT_SCRIPTS + ["scripts/check-ci.sh"]
# Never a real release, so a script that still ran a pin of its own shows it.
SENTINEL = "0.0.0-test"
PINNED = json.dumps({"klt": {"pin": SENTINEL}})

BROKEN_TOOLCHAINS = [
    pytest.param("{", id="not_json"),
    pytest.param("{}", id="no_klt_key"),
    pytest.param('{"klt": {}}', id="no_pin_key"),
]

STUB = """#!/usr/bin/env bash
# Stands in for `uvx`: records its argv, prints a version line, exits STUB_RC.
printf '%s\\n' "$*" >> "${ARGV_LOG}"
printf 'klt %s\\n' "${STUB_VERSION}"
exit "${STUB_RC}"
"""


def run_script(script, toolchain, files=None, version="0.0.0-other", rc=0):
    """Run <script> from a scratch tree whose layout/toolchain.json is
    <toolchain>; <files> maps further repo-relative paths to content.
    Return (exit status, stdout, stderr, the stub's argv lines)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        inputs = [script, "sim/env.sh", "design/netlist/sg13g2-pa.spice"]
        if script == "layout/pa/check-connectivity.sh":
            inputs += ["layout/pa/lvs_reference.py", "layout/pa/lvs-reference.spice",
                       "layout/pa/lvs-reference.provenance.json"]
        for rel in inputs:
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, tmp / rel)
        (tmp / TOOLCHAIN).parent.mkdir(parents=True, exist_ok=True)
        (tmp / TOOLCHAIN).write_text(toolchain)
        for rel, text in (files or {}).items():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text(text)
        argv_log = tmp / "argv.log"
        argv_log.touch()
        stubs = tmp / "bin"
        stubs.mkdir()
        (stubs / "uvx").write_text(STUB)
        (stubs / "uvx").chmod(0o755)
        env = {k: v for k, v in os.environ.items() if k != "KLT"}
        # scripts/check-ci.sh runs whatever `python3` is first on PATH, so that
        # is the interpreter running these tests.
        path = [str(stubs)]
        if (Path(sys.executable).parent / "python3").exists():
            path.append(str(Path(sys.executable).parent))
        env["PATH"] = os.pathsep.join(path + [env["PATH"]])
        env.update(ARGV_LOG=str(argv_log), STUB_VERSION=version, STUB_RC=str(rc))
        proc = subprocess.run(["bash", str(tmp / script)], capture_output=True,
                              text=True, env=env, cwd=tmp, timeout=120)
        return proc.returncode, proc.stdout, proc.stderr, argv_log.read_text().splitlines()


@pytest.mark.parametrize("broken", BROKEN_TOOLCHAINS)
@pytest.mark.parametrize("script", SCRIPTS)
def test_an_unreadable_pin_stops_the_script_by_name(script, broken):
    rc, _, err, argv = run_script(script, broken)
    assert rc == 3, err
    assert f"{Path(script).name}: KLT_PIN_UNREADABLE" in err
    assert TOOLCHAIN in err
    assert argv == []


@pytest.mark.parametrize("script", LAYOUT_SCRIPTS)
def test_layout_scripts_run_klt_at_the_toolchain_pin(script):
    # The stub fails, so the script stops at its first klt call.
    rc, _, _, argv = run_script(script, PINNED, rc=1)
    assert rc == 1
    assert len(argv) == 1
    assert argv[0].startswith(f"--from klayout-tools=={SENTINEL} ")


def test_check_ci_compares_the_installed_version_with_the_toolchain_pin():
    rc, out, err, argv = run_script("scripts/check-ci.sh", PINNED)
    assert argv == [f"--from klayout-tools=={SENTINEL} klt --version"]
    assert rc == 3
    assert "KLT_VERSION_MISMATCH" in err
    assert f"pinned to {SENTINEL}" in err
    assert "unit-tests" not in out


def test_check_ci_goes_past_a_version_equal_to_the_toolchain_pin():
    # The scratch tree has no tests and no evidence, so the checks themselves
    # fail; what is under test is that the pin assertion let them run.
    rc, out, _, _ = run_script("scripts/check-ci.sh", PINNED, version=SENTINEL)
    assert f"scripts/check-ci.sh: klt {SENTINEL} via" in out
    assert "unit-tests" in out
    assert rc == 1


def test_default_report_name_carries_the_toolchain_pin():
    # An existing report stops check-connectivity.sh before any klt run. The
    # name is dated in UTC, so the day may turn between the test and the script.
    today = datetime.now(timezone.utc).date()
    names = [f"layout/reports/connectivity-klt-{SENTINEL}-{(today + timedelta(days=d)):%Y%m%d}.json"
             for d in (0, 1)]
    rc, _, err, argv = run_script("layout/pa/check-connectivity.sh", PINNED,
                                  files={name: "" for name in names})
    assert rc == 2
    assert any(f"check-connectivity.sh: {name} exists" in err for name in names)
    assert argv == []
