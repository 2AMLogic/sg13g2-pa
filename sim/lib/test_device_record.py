"""The npn13G2 device record renders from its committed corner archive alone,
and writes nothing else.

`summarize.py` used to write a `<record>.dc.json` sidecar of the simulated Ic
cells beside every record. Commit 2617de14 made the load-line study analytic,
and nothing has read that file since: the same currents are measurements in
`corners/<record>/dc_family.report.json`, and the renderer turns them into the
record's Ic-Vce and fT tables. The writer is gone (issue #219), so these tests
hold the two facts that made it safe to drop:

- the archive alone reproduces every committed record's data tables byte for
  byte, so no current a record carries depended on the sidecar, and
- a render's only output is the record on stdout, which `run_device.sh`
  redirects into `records/<id>.md`; nothing is written under `records/` or
  `corners/`.

The fixture is the committed runs themselves, so the assertions are against
real `klt sim` reports, not a hand-written shape. No simulator or PDK is
needed.
"""
import contextlib
import glob
import io
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
STUDY = os.path.join(REPO, "sim", "device-npn13g2")
sys.path.insert(0, HERE)
from script_loader import load_script  # noqa: E402


SUMMARIZE_PY = os.path.join(STUDY, "summarize.py")
SUMMARIZE = load_script("_device_record_summarize", SUMMARIZE_PY)

RECORDS = sorted(glob.glob(os.path.join(STUDY, "records", "*.md")))
NEWEST = os.path.basename(RECORDS[-1])[:-len(".md")]
# The two sections carrying the simulated currents.
DATA_SECTIONS = ("## Ic-Vce family (simulated, mA)",
                 "## fT vs Ic at Vce = 1.0 V (simulated)")


def record_id(record):
    return os.path.basename(record)[:-len(".md")]


def render(rid):
    """Run summarize.py over a committed run as run_device.sh does: (status, text)."""
    argv = [
        "summarize.py", rid, "abc1234", "0", "klt 0.9.0", "ngspice-46",
        os.path.join(STUDY, "records", f"{rid}.pdk-provenance.json"),
        os.path.join(STUDY, "corners", rid),
    ]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = SUMMARIZE.main(argv)
    return rc, out.getvalue()


def sections(text):
    """`{## heading: body}` for a record's level-2 sections."""
    out, heading = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line
            out[heading] = []
        elif heading is not None:
            out[heading].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def evidence_tree():
    """`{path: (size, mtime_ns)}` for every file under records/ and corners/."""
    tree = {}
    for sub in ("records", "corners"):
        for root, _dirs, files in os.walk(os.path.join(STUDY, sub)):
            for fn in files:
                path = os.path.join(root, fn)
                st = os.stat(path)
                tree[os.path.relpath(path, STUDY)] = (st.st_size, st.st_mtime_ns)
    return tree


@pytest.fixture(scope="module")
def rendered():
    """`{record id: (status, text)}`, each rendered from its own committed corners."""
    return {record_id(p): render(record_id(p)) for p in RECORDS}


def test_data_tables_render_from_the_corner_archive_alone(rendered):
    """No sidecar to read: every committed record's currents come back unchanged."""
    assert rendered, "no committed device records found"
    for rid, (rc, text) in rendered.items():
        assert rc == 0, f"{rid} did not render as all-pass"
        with open(os.path.join(STUDY, "records", f"{rid}.md")) as fh:
            committed = sections(fh.read())
        fresh = sections(text)
        for heading in DATA_SECTIONS:
            assert fresh[heading] == committed[heading], f"{rid}: {heading} differs"


def test_a_render_writes_nothing_under_records_or_corners():
    """The record is stdout alone; no sidecar appears beside it."""
    before = evidence_tree()
    rc, text = render(NEWEST)
    assert rc == 0
    heading = f"# npn13G2 single-device load-line study, record {NEWEST}"
    assert text.startswith(heading)
    assert evidence_tree() == before
