"""Resolve klt artifact references against the archive containing the report."""
from pathlib import Path

REPORT_SUFFIX = ".report.json"


def sidecar_path(artifact, report_path, *, require_run_dir=False):
    """Locate an artifact beside its report.

    Relative paths are relative to the report. For a klt report
    (`<run>.report.json`), absolute paths are re-rooted into the archived
    `<run>/` subtree, including the shard and corner directories.
    For other report names, accept direct paths unless require_run_dir is set.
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
