"""Test-only helpers: import a repo script (not a package) by path, and walk
the non-test modules under ``sim/``.

Scripts outside ``sim/lib/`` (summarizers, bench generators, record renderers)
are not importable by name, so the unit tests load them by repo-relative path.
This is not imported by any renderer, so it is outside every renderer's
``sim/lib`` import closure.
"""
import importlib.util
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_script(name, relpath):
    """Execute ``relpath`` (relative to the repo root) as module ``name``."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, relpath))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def sim_modules(exclude=()):
    """Every non-test module under ``sim/``, as repo-relative paths.

    The one walk behind every roster guard -- which modules import ``bench_gen``
    or ``provenance``, or define the PVT cell helpers -- so two guards cannot
    walk ``sim/`` differently. ``exclude`` names repo-relative paths to leave
    out, typically the module that owns the thing the guard is about.
    """
    for root, _dirs, files in os.walk(os.path.join(REPO, "sim")):
        for fn in sorted(files):
            if fn.endswith(".py") and not fn.startswith("test_"):
                rel = os.path.relpath(os.path.join(root, fn), REPO)
                if rel not in exclude:
                    yield rel
