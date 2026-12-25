"""The one reader for klt's ``complex_vectors.json`` sidecar.

Every record renderer that reduces the AC benches' port vectors -- the
ac-gain / ac-stability records (``sim/lib/ac_record.py``) and the Monte Carlo
pilot's AC draw loop (``sim/mc-pilot/mc_pilot_record.py``) -- reads the sidecar
through ``load_complex_vectors``, so the lookup and the decoding of the real
and imaginary arrays live once (issue #265). What a renderer does with the
arrays -- grading a cell, skipping a missing draw -- stays with its caller.

klt records each sidecar's absolute path as the submit host saw it. The
archive keeps the subtree named after the report -- the shard job and corner
directories included -- beside the report, so ``sidecar_path`` re-roots the
recorded path there and a render from a checkout reads the archive's own copy
instead of opening a path that only existed on the submit host.
"""
import json
from pathlib import Path

import numpy as np

REPORT_SUFFIX = ".report.json"


def sidecar_path(artifact, report_path, *, require_run_dir=False):
    """Where ``artifact`` (a report's ``artifacts.complex_vectors`` string) is read
    from, for the report at ``report_path``.

    A relative reference is taken relative to the report. An absolute one in a
    klt report (``<run>.report.json``) must run through the ``<run>/``
    subtree: it is re-rooted beside the report and only that copy is read --
    the committed evidence, never whatever the submit host's path holds now.
    For other report names the AC renderer accepts direct paths. The pilot
    sets ``require_run_dir`` to apply the run-directory check to every absolute path.
    """
    report_path = Path(report_path)
    sidecar = Path(artifact)
    if not sidecar.is_absolute():
        return report_path.parent / sidecar
    if require_run_dir:
        run_dir = report_path.name.partition(REPORT_SUFFIX)[0]
    else:
        run_dir = report_path.name.removesuffix(REPORT_SUFFIX)
        if run_dir == report_path.name:
            return sidecar
    root = next((p for p in sidecar.parents if p.name == run_dir), None)
    if root is None:
        raise ValueError(f"{sidecar} is outside the {run_dir} run directory")
    return report_path.parent / run_dir / sidecar.relative_to(root)


def _checked_samples(values, name, shape=None):
    if not isinstance(values, list) or any(type(v) not in (int, float) for v in values):
        raise ValueError(f"{name} must be a one-dimensional array of numbers")
    samples = np.array(values, dtype=float)
    if shape is not None and samples.shape != shape:
        raise ValueError(f"{name} has {samples.size} samples; expected {shape[0]}")
    if not np.all(np.isfinite(samples)):
        raise ValueError(f"{name} contains non-finite samples")
    return samples


def load_complex_vectors(
    artifact, report_path, *, require_run_dir=False, validate_samples=False
):
    """Read (frequency array, named complex arrays) from the archived sidecar.

    Evidence callers can require finite numeric samples and reject component
    lengths that would otherwise broadcast when combining real and imaginary data.
    """
    with sidecar_path(artifact, report_path, require_run_dir=require_run_dir).open() as fh:
        side = json.load(fh)
    if validate_samples:
        freq = _checked_samples(side["frequency_hz"], "frequency_hz")
        data = {
            name: _checked_samples(v["real"], f"{name}.real", freq.shape)
            + 1j * _checked_samples(v["imag"], f"{name}.imag", freq.shape)
            for name, v in side["data"].items()
        }
        return freq, data
    freq = np.array(side["frequency_hz"], dtype=float)
    data = {name: np.array(v["real"], dtype=float) + 1j * np.array(v["imag"], dtype=float)
            for name, v in side["data"].items()}
    return freq, data
