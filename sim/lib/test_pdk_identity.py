"""Regression tests for PDK identity reporting in setup and model-input hashing.

The scanner recognizes six model-file suffixes when following a reference,
but the missing-file diagnostic repeated only five of them, so a corner
library `.include`-ing a missing `.mod` file was silently skipped and
preflight exited 0 (issue #177).

The hashing tests drive the helper end to end on a fixture PDK (tarball-marker
identity route, no network, no installed PDK): both files hashed when the
referenced `.mod` exists, exit 3 with PDK_MODEL_INPUT_MISSING when it does
not, and a single-argument `.lib` section name still accepted rather than
treated as a file reference.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "sim" / "tools" / "pdk_identity.py"
PINNED_TAG = json.loads((REPO / "sim" / "pdk.json").read_text())["release_tag"]
MARKER_RELEASE = PINNED_TAG.removeprefix("v")

CORNER_LIB = """* fixture corner library
.lib hbt_typ
.include model.mod
.endl hbt_typ
"""

SECTION_ONLY_LIB = """* fixture library with only a section name
.lib hbt_typ
* model content inside the section
.endl hbt_typ
"""


def run_tool(tmp, corner_text):
    """Install a fixture PDK + corner library; return the completed process."""
    pdk_dir = tmp / "ihp-sg13g2"
    pdk_dir.mkdir()
    (pdk_dir / ".fetched-version").write_text("test-release\n")
    pin = tmp / "pdk.json"
    pin.write_text(json.dumps({"release_tag": "test-release",
                               "variant": "ihp-sg13g2"}))
    corner = tmp / "corner.lib"
    corner.write_text(corner_text)
    return subprocess.run(
        [sys.executable, "-I", str(TOOL), str(pin), str(pdk_dir), str(corner)],
        check=False, capture_output=True, text=True, timeout=60)


def model_inputs(proc):
    return {os.path.realpath(e["path"]): e["sha256"]
            for e in json.loads(proc.stdout)["model_inputs"]}


def test_mod_include_present_hashes_both_files():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "model.mod").write_text("* fixture model file\n")
        proc = run_tool(tmp, CORNER_LIB)
        assert proc.returncode == 0, proc.stderr
        want = {
            os.path.realpath(str(tmp / "corner.lib")):
                hashlib.sha256(b"* fixture corner library\n.lib hbt_typ\n"
                               b".include model.mod\n.endl hbt_typ\n").hexdigest(),
            os.path.realpath(str(tmp / "model.mod")):
                hashlib.sha256(b"* fixture model file\n").hexdigest(),
        }
        assert model_inputs(proc) == want


def test_missing_mod_include_fails_preflight():
    with tempfile.TemporaryDirectory() as tmp:
        proc = run_tool(Path(tmp), CORNER_LIB)
        assert proc.returncode == 3
        assert "PDK_MODEL_INPUT_MISSING" in proc.stderr
        assert "model.mod" in proc.stderr


def test_single_argument_lib_section_name_is_not_a_file_reference():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        proc = run_tool(tmp, SECTION_ONLY_LIB)
        assert proc.returncode == 0, proc.stderr
        inputs = model_inputs(proc)
        assert list(inputs) == [os.path.realpath(str(tmp / "corner.lib"))]


@pytest.fixture
def setup_pdk(tmp_path, monkeypatch):
    pdk = tmp_path / "ihp-sg13g2"
    models = pdk / "libs.tech" / "ngspice" / "models"
    models.mkdir(parents=True)
    (models / "cornerHBT.lib").write_text(SECTION_ONLY_LIB)

    ngspice = tmp_path / "ngspice"
    ngspice.write_text("#!/bin/sh\nexit 0\n")
    ngspice.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.setenv("PDK_ROOT", str(pdk.parent))
    monkeypatch.setenv("PDK", pdk.name)
    monkeypatch.setenv("HOME", str(tmp_path))
    return pdk


def run_setup_check():
    return subprocess.run(
        [REPO / "scripts" / "setup-env.sh", "--check"],
        check=False, capture_output=True, text=True, timeout=60)


def test_dut_sidecar_hashes_passive_libraries_models_and_preload(setup_pdk, tmp_path):
    (setup_pdk / ".fetched-version").write_text(MARKER_RELEASE)
    tech = setup_pdk.resolve() / "libs.tech/ngspice"
    models = tech / "models"
    cap = models / "capacitors.mod"
    res = models / "resistors.mod"
    (models / "cornerCAP.lib").write_text(f".include {cap.name}\n")
    (models / "cornerRES.lib").write_text(f".include {res.name}\n")
    cap.write_text("* capacitor model\n")
    res.write_text("* resistor model\n")
    osdi = tech / "osdi" / "r3_cmc.osdi"
    osdi.parent.mkdir()
    osdi.write_bytes(b"\0resistor object")

    def sidecar(run):
        script = """
source sim/env.sh >/dev/null
sim_require_pdk test --dut-passives
SCRIPT_DIR="$1"
sim_begin_record
cat "$PROV"
"""
        proc = subprocess.run(
            ["bash", "-euc", script, "bash", tmp_path / run],
            cwd=REPO, text=True, capture_output=True, check=True)
        return model_inputs(proc)

    before = sidecar("original")
    inputs = [models / "cornerHBT.lib", models / "cornerCAP.lib", models / "cornerRES.lib",
              cap, res, osdi]
    assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    for changed in (cap, res, osdi):
        changed.write_bytes(changed.read_bytes() + b"\nupdated")
        after = sidecar(changed.name)
        assert after == {**before, str(changed): hashlib.sha256(changed.read_bytes()).hexdigest()}
        assert after[str(changed)] != before[str(changed)]
        before = after


def test_setup_reports_variant_marker_over_parent(setup_pdk):
    (setup_pdk / ".fetched-version").write_text(MARKER_RELEASE)
    (setup_pdk.parent / ".fetched-version").write_text("0.2.0")
    proc = run_setup_check()
    assert f"setup-env.sh: PDK identity OK ({MARKER_RELEASE})" in proc.stdout.splitlines()
    assert "OSDI_MISSING" in proc.stderr


def test_setup_reports_missing_model(setup_pdk):
    (setup_pdk / ".fetched-version").write_text(MARKER_RELEASE)
    corner = setup_pdk / "libs.tech" / "ngspice" / "models" / "cornerHBT.lib"
    corner.unlink()
    proc = run_setup_check()
    assert proc.returncode == 3
    assert f"PDK_MODEL_INPUT_MISSING: {corner}" in proc.stderr
    assert "PDK_IDENTITY_MISMATCH" not in proc.stderr


def test_setup_reports_mismatch_once(setup_pdk):
    (setup_pdk / ".fetched-version").write_text("0.2.0")
    proc = run_setup_check()
    assert proc.returncode == 3
    assert proc.stderr.count("PDK_IDENTITY_MISMATCH") == 1
    assert "installed release '0.2.0'" in proc.stderr
    assert f"pinned '{PINNED_TAG}'" in proc.stderr


def test_setup_reports_exact_git_tag(setup_pdk):
    subprocess.run(["git", "init", "-q"], cwd=setup_pdk, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
         "commit", "-q", "--allow-empty", "-m", "Fixture PDK"],
        cwd=setup_pdk, check=True)
    subprocess.run(["git", "tag", PINNED_TAG], cwd=setup_pdk, check=True)
    proc = run_setup_check()
    assert f"setup-env.sh: PDK identity OK ({PINNED_TAG})" in proc.stdout.splitlines()
    assert "OSDI_MISSING" in proc.stderr
