"""The one reader for klt's ``complex_vectors.json`` sidecar.

Every record renderer that reduces the AC benches' port vectors -- the
ac-gain / ac-stability records (``sim/lib/ac_record.py``) and the Monte Carlo
pilot's AC draw loop (``sim/mc-pilot/mc_pilot_record.py``) -- reads the sidecar
through ``load_complex_vectors``, so the lookup and the decoding of the real
and imaginary arrays live once (issue #265). What a renderer does with the
arrays -- grading a cell, skipping a missing draw -- stays with its caller.
"""
import json

import numpy as np

from artifact_paths import sidecar_path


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
