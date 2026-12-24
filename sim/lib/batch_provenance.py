"""Summarize a batch report's final fleet and reconstruct run history from saved artifacts."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from finding_trackers import plural


def remote_md(remote):
    """The `remote` block for the record's Conditions bullet.

    A single-job submit is printed whole, as it always has been. A **sharded** one
    (`request.remote.hosts > 1`, which the matched bench sets) comes back as
    `{"fleet": [... one full block per shard ...]}`, and each block carries the worker's
    whole environment capture -- ten of them is some 15 kB of JSON in one bullet, which
    buries the record it is supposed to annotate. Summarize those to the identity a
    record actually needs: how many shards, which jobs, and the instance/region/engine
    they agreed on. The full blocks stay in the committed
    `corners/<id>/psat_sweep_match.report.json`, which is where someone auditing the run
    would look anyway.

    The summary is **round-local**: after a `--resume` run this report's fleet is the
    LAST round's launched set, not the whole run's (issue #194) -- the whole-run
    picture is `sharded_run_md`'s to state, next to this line.

    klt writes ``null`` in place of a shard with no fleet block. That covers a
    shard never launched and also one that did launch (still running under
    ``--collect-partial``, or lost afterwards), so a ``null`` alone says nothing
    about launch history: it is counted and skipped.

    ``unlaunched_shards`` is a count over klt's whole shard map, including
    entries carried over from earlier rounds, so it is not this round's: a
    completed resume can still carry it. It is stated only beside a ``null``
    slot, and attributed to the shard map.
    """
    if not isinstance(remote, dict):
        return remote
    fleet = remote.get("fleet")
    if not isinstance(fleet, list) or not fleet:
        return remote
    launched = [s for s in fleet if isinstance(s, dict)]
    missing = len(fleet) - len(launched)
    def uniq(key):
        vals = sorted({str(s.get(key)) for s in launched if s.get(key) is not None})
        return ", ".join(vals) if vals else "n/a"
    ids = ", ".join(str(s.get("job_id", "?")) for s in launched)
    if len(launched) > 20:
        ids = ", ".join(str(s.get("job_id", "?")) for s in launched[:20]) \
            + f", ... (+{len(launched) - 20} more)"
    elapsed = [s.get("elapsed_seconds") for s in launched
               if s.get("elapsed_seconds") is not None]
    elapsed_range = f"{min(elapsed)}-{max(elapsed)} s" if elapsed else "n/a"
    # Round-local wall clock from the fleet blocks' own client timestamps: first
    # submit (launch stamp where a block carries no submit stamp -- that happens
    # on resumed shards) to last terminal state, within THIS round only.
    wall = "n/a"
    starts = [_ts(s.get("client_submitted_at")) or _ts(s.get("client_launched_at"))
              for s in launched]
    starts = [t for t in starts if t is not None]
    ends = [t for s in launched if (t := _ts(s.get("client_status_terminal_at"))) is not None]
    if starts and ends:
        wall = f"{(max(ends) - min(starts)).total_seconds():.0f} s"
    head = f"{len(launched)} fleet shards in this report's final round (round-local)"
    if missing:
        head = (f"{len(launched)} of {len(fleet)} fleet shards in this report's "
                "final round (round-local) carry a fleet block")
        never = remote.get("unlaunched_shards")
        if never:
            head += (f"; klt's shard map counts {plural(never, 'shard')} submitted "
                     "but never launched (`unlaunched_shards`)")
    return (f"{head}; "
            f"provider {uniq('provider')}; "
            f"region {uniq('region')}; instance_type {uniq('instance_type')}; "
            f"lifecycle {uniq('lifecycle')}; runner klt {uniq('runner_klt_version')}; "
            f"elapsed {elapsed_range}; round-local wall clock (first evidenced "
            f"submit or launch to last evidenced terminal) {wall}; "
            f"job ids: {ids}"
            + "  -- full per-shard environment capture in corners/<id>/*.report.json")


def _ts(x):
    """Read an offset-aware artifact timestamp in UTC, if present and usable."""
    if not isinstance(x, str):
        return None
    try:
        timestamp = datetime.fromisoformat(x.replace("Z", "+00:00"))
    except ValueError:
        return None
    return timestamp.astimezone(timezone.utc) if timestamp.tzinfo else None


# Only these messages establish the action. A status mention, capacity refusal
# or submission in an earlier attempt does not date a job's launch.
_JOB_EVENT = re.compile(
    r"batch job (klt-sim-[0-9a-f]+) "
    r"(submitting\b|launched; re-attach\b|had been submitted but never launched; launched it\b)"
)


def _rounds_md(run, bench):
    """Group distinct submissions and launches by the log that records the event."""
    numbered = {}
    unnumbered = []
    initial = run / f"{bench}.stderr"
    if initial.is_file():
        numbered[0] = [initial]
    for path in sorted(run.glob(f"{bench}.resume*.stderr")):
        match = re.fullmatch(r"resume([1-9][0-9]*)(?:\..+)?\.stderr",
                             path.name[len(bench) + 1:])
        if match:
            numbered.setdefault(int(match[1]), []).append(path)
        else:
            unnumbered.append(path)

    def label(i):
        return f"resume{i}" if i else "initial"

    groups = [(label(i), numbered[i]) for i in sorted(numbered)]
    groups.extend((f"unnumbered resume (`{p.name}`)", [p]) for p in unnumbered)
    if not groups:
        return ["no submit stderr found for the initial or resume rounds"], set()

    lines = []
    all_launched = set()
    for name, paths in groups:
        submitted, launched = set(), set()
        for path in paths:
            with path.open(errors="replace") as fh:
                for line in fh:
                    event = _JOB_EVENT.search(line)
                    if event:
                        ids = submitted if event[2] == "submitting" else launched
                        ids.add(event[1])
        launch_word = "launch" if len(launched) == 1 else "launches"
        lines.append(f"{name}: {len(submitted)} submitted, {len(launched)} {launch_word} logged")
        all_launched.update(launched)

    summary = [f"{plural(len(numbered), 'identified attempt')} evidenced by stderr ({'; '.join(lines)})"]
    missing = []
    if 0 not in numbered:
        missing.append("initial")
    previous = 0
    for i in sorted(numbered):
        if i > previous + 1:
            first, last = label(previous + 1), label(i - 1)
            missing.append(first if first == last else f"{first} through {last}")
        previous = i
    if missing:
        summary.append(f"missing round logs: {', '.join(missing)}")
    if unnumbered:
        summary.append("the unnumbered resume logs do not establish their round numbers")
    elif len(numbered) == 1 and 0 in numbered:
        summary.append("only the initial submit log is available")
    return summary, all_launched


def _artifact(path):
    try:
        with path.open() as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def sharded_run_md(rid, run_dir, bench, remote):
    """Describe the run using only the artifacts saved alongside its report."""
    run = Path(run_dir)
    request_remote = _artifact(run / f"{bench}.request.json").get("remote")
    declared = request_remote.get("hosts") if isinstance(request_remote, dict) else None
    source = "saved request (`remote.hosts`)"
    if declared is None:
        declared = _artifact(run / f"{bench}.dry-run.json").get("hosts")
        source = "run's dry-run manifest (`hosts`)"
    if declared is None:
        o = ["declared shards per attempt unknown (no host count in the saved request or dry-run manifest)"]
    else:
        o = [f"the {source} declares {declared} shards per attempt"]

    rounds, logged_ids = _rounds_md(run, bench)
    o.extend(rounds)
    receipts, launches, completions = set(), [], {}
    for path in (run / bench).glob("*/batch-receipt-*.json"):
        receipt = _artifact(path)
        job = receipt.get("job_id")
        start, end = _ts(receipt.get("launched_at")), _ts(receipt.get("completed_at"))
        if job and (start or end):
            receipts.add(job)
            if start:
                launches.append(start)
            if end:
                completions[job] = max(end, completions.get(job, end))

    # Null entries are shards with no fleet block (see remote_md): they are named
    # in the stamp count and add no job ID here, launched or not.
    blocks = [s for s in remote.get("fleet", []) if isinstance(s, dict)]
    fleet_ids = {s["job_id"] for s in blocks if s.get("job_id")}
    distinct = logged_ids | receipts | fleet_ids
    o.append(f"{plural(len(distinct), 'distinct launched job ID')} evidenced across round logs, "
             f"timed receipts and final fleet ({len(logged_ids)} in launch messages, "
             f"{len(receipts)} with timed receipts, {len(fleet_ids)} in final fleet)")
    if receipts - logged_ids:
        o.append(f"no round launch message for {plural(len(receipts - logged_ids), 'receipt-backed job ID')}")
    if not receipts:
        o.append(f"no timestamped launch or completion receipts found under `corners/{rid}/{bench}/`")

    if launches and completions:
        start, end = min(launches), max(completions.values())
        o.append(f"receipt interval, first evidenced launch {start:%Y-%m-%dT%H:%M:%SZ} "
                 f"to last evidenced completion {end:%Y-%m-%dT%H:%M:%SZ} = "
                 f"{(end - start).total_seconds():.0f} s (launch-to-completion, "
                 f"idle gaps included)")
    else:
        o.append("the launch-to-completion span is unknown without both receipt endpoints")
    incomplete = len(receipts - completions.keys())
    if incomplete:
        o.append(f"no completion timestamp for {plural(incomplete, 'receipt-backed job')}")
    submitted = sum(_ts(s.get("client_submitted_at")) is not None for s in blocks)
    nulls = len(remote.get("fleet", [])) - len(blocks)
    stamps = (f"{submitted} of {len(remote.get('fleet', []))} final-fleet entries "
              "carry `client_submitted_at`")
    if nulls:
        stamps += f", {nulls} of them null (no fleet block)"
    o.append(stamps + "; "
             "final-round stamps alone cannot date the whole run's first submission")
    # -- the stale tail flags the final report can carry after a resume -------
    tail = []
    if remote.get("unlaunched_shards"):
        tail.append("`unlaunched_shards` counts shards submitted but never launched "
                    "over klt's whole shard map, which can carry entries from "
                    "earlier rounds, so it need not be the final round's")
    if remote.get("resumable"):
        tail.append("`resumable` is klt's incomplete, resumable signal, set for a "
                    "nonzero `unlaunched_shards`, for units left unrun or for "
                    "shards left unfinished, so alone it says neither which "
                    "applies nor whether the whole run completed")
    if tail:
        o.append("the final report's fleet line above is round-local -- the LAST "
                 "round's launched set")
        o.extend(tail)
        o.append("whole-run completion is the committed corner-matrix report verdict")
    return "Sharded run provenance (whole run): " + "; ".join(o) + "."
