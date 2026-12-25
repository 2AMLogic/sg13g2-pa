"""Resolve the deck a klt report measured and describe its passive models."""
import re
from pathlib import Path

from provenance import sha


def reported_digest(report):
    env_hash = (report.get("environment") or {}).get("netlist_sha256")
    input_hash = ((report.get("provenance") or {}).get("input") or {}).get("content_hash")
    if input_hash:
        if not isinstance(input_hash, str) or not input_hash.startswith("sha256:"):
            return None
        digest = input_hash.removeprefix("sha256:")
        if env_hash and env_hash != digest:
            return None
        return digest
    return env_hash


def measured_deck(path, digest, run_dir=None, *, archive_dir=None):
    """A run snapshot takes precedence. Every candidate must match the digest."""
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    inputs = Path(run_dir) / "inputs" if run_dir else None
    archive = archive_dir if archive_dir is not None else path.parent / "decks"
    candidates = (path, archive / f"{digest}.spice")
    if inputs and inputs.is_dir():
        candidates = (inputs / path.name,)
    for candidate in candidates:
        if candidate.is_file() and sha(candidate) == digest:
            return candidate
    return None


def model_summary(report, deck):
    """Describe the verified DUT cards and only the libraries the report lists."""
    models = "The DUT passive models could not be verified."
    if deck:
        dut = re.search(r"^\.subckt\s+sg13g2-pa\b(.*?)^\.ends\b", deck.read_text(), re.I | re.M | re.S)
        cards = {}
        if dut:
            for line in dut[1].lower().splitlines():
                tokens = line.split()
                if tokens:
                    cards[tokens[0]] = tokens[1:]
        if all(name in cards for name in ("cin", "cblock", "rb")):
            models = "The DUT uses ideal capacitor and resistor cards for `Cin`, `Cblock` and `Rb`."
        elif (cards.get("xcin", [])[2:3] == ["cap_cmim"]
              and cards.get("xcblock", [])[2:3] == ["cap_cmim"]
              and cards.get("xrb", [])[3:4] == ["rppd"]):
            models = ("The DUT uses PDK devices (`cap_cmim`, `rppd`) for "
                      "`Cin`, `Cblock` and `Rb` (decision record 0008).")
    libs = (report.get("environment") or {}).get("corner_section_libs") or []
    names = [f"`{lib['name']}`" for lib in libs if lib.get("name")]
    if names:
        return models + " The report lists " + ", ".join(names) + " as corner libraries."
    return models + " The report lists no corner libraries."
