"""Batch provenance from synthetic partial runs and the archived matched run."""

import json
import os
from pathlib import Path

from batch_provenance import remote_md, sharded_run_md


def test_a_single_job_remote_block_is_printed_unchanged():
    """The bare bench does not shard, and its record's wording must not move."""
    one = {"provider": "aws-batch-fleet", "job_id": "klt-sim-abc", "region": "us-east-1"}
    assert remote_md(one) is one
    assert remote_md("n/a") == "n/a"
    assert remote_md({"fleet": []}) == {"fleet": []}


def test_a_sharded_remote_block_is_summarized_not_dumped():
    """`remote.hosts: 10` returns ten full worker captures -- ~15 kB in one bullet."""
    shard = {
        "provider": "aws-batch-fleet", "region": "us-east-1",
        "instance_type": "m7i.4xlarge", "lifecycle": "spot",
        "runner_klt_version": "0.9.0", "elapsed_seconds": 34,
        "worker_environment": {"simulator": {"version_banner": "x" * 2000}},
    }
    fleet = [dict(shard, job_id=f"klt-sim-{k:04x}", elapsed_seconds=30 + k)
             for k in range(10)]
    out = remote_md({"fleet": fleet})
    assert isinstance(out, str)
    assert "10 fleet shards" in out
    assert "elapsed 30-39 s" in out
    assert "klt-sim-0000" in out and "klt-sim-0009" in out   # every job id is named
    assert "m7i.4xlarge" in out and "us-east-1" in out
    # the point: the worker capture is NOT inlined
    assert "version_banner" not in out and "x" * 100 not in out
    assert len(out) < 800
    # and it says where the full capture lives
    assert "report.json" in out


def test_the_round_local_wall_clock_uses_launch_stamps_when_submit_stamps_are_absent():
    """A fleet block with no `client_submitted_at` still gets a span -- from its
    launch stamp, labelled as such, never silently narrower (issue #194)."""
    fleet = [{"provider": "aws-batch-fleet", "job_id": "klt-sim-0000",
              "client_submitted_at": None,
              "client_launched_at": "2026-11-21T15:54:31Z",
              "client_status_terminal_at": "2026-11-21T16:00:31Z",
              "elapsed_seconds": 30}]
    out = remote_md({"fleet": fleet})
    assert "360 s" in out
    assert "first evidenced submit or launch" in out
    assert "round-local" in out


# --- shards a capacity refusal leaves submitted but not launched -------------
#
# klt writes null in `remote.fleet` for a shard with no fleet block. A matched
# run on the DR 0008 DUT (2026-12-23) lost 257 of its 261 shards to
# `batch_no_capacity`, and the record renderer crashed on the first null instead
# of writing the record.


def test_a_shard_with_no_fleet_block_is_counted_not_dereferenced():
    shard = {"provider": "aws-batch-fleet", "job_id": "klt-sim-0000",
             "region": "us-east-1", "instance_type": "c7i.4xlarge",
             "lifecycle": "spot", "runner_klt_version": "0.10.0",
             "elapsed_seconds": 42,
             "client_submitted_at": "2026-12-23T22:11:38Z",
             "client_status_terminal_at": "2026-12-23T22:27:17Z"}
    fleet = [shard, None,
             dict(shard, job_id="klt-sim-0001", elapsed_seconds=46,
                  client_status_terminal_at="2026-12-23T22:33:08Z"),
             None, None]
    out = remote_md({"fleet": fleet, "unlaunched_shards": 3, "resumable": True})
    assert ("2 of 5 fleet shards in this report's final round (round-local) "
            "carry a fleet block") in out
    assert "klt's shard map counts 3 shards submitted but never launched" in out
    assert "elapsed 42-46 s" in out                 # only the launched blocks
    assert "1290 s" in out                          # 22:11:38 -> 22:33:08
    assert "klt-sim-0000" in out and "klt-sim-0001" in out
    assert "None" not in out


def test_a_round_that_launched_nothing_still_summarizes():
    out = remote_md({"fleet": [None, None, None], "unlaunched_shards": 3,
                     "resumable": True})
    assert "0 of 3 fleet shards in this report's final round (round-local)" in out
    assert "klt's shard map counts 3 shards submitted but never launched" in out
    assert "provider n/a" in out and "elapsed n/a" in out


def _write_round_stderr(path, submitted, launched=(), resumed=(), mentions=()):
    """A round's submit stderr: `submitting` lines name what the round sent;
    bare status mentions name nothing (a mention is not a launch)."""
    lines = [f"klt: batch job {j} submitting to s3://<bucket>/jobs/{j}" for j in submitted]
    lines += [f"klt: batch job {j} launched; re-attach with klt" for j in launched]
    lines += [f"klt: batch job {j} had been submitted but never launched; launched it" for j in resumed]
    lines += [f"klt: batch job {j} status RUNNING (attempt 2)" for j in mentions]
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")


def _write_receipt(run_dir, bench, job, launched, completed=None):
    """The launch evidence for one shard: a batch receipt."""
    d = os.path.join(run_dir, bench, job)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"batch-receipt-{job}.json"), "w") as fh:
        json.dump({"job_id": job, "launched_at": launched, "completed_at": completed,
                   "state": "done" if completed else None}, fh)


def _run_dir(tmp_path, declared=None):
    run = tmp_path / "corners" / "rid"
    run.mkdir(parents=True)
    if declared is not None:
        (run / "psat_sweep_match.request.json").write_text(json.dumps({"remote": {"hosts": declared}}))
    return run


def test_a_resumed_sharded_run_reports_whole_run_provenance(tmp_path):
    """One job from the initial submission first launches on resume. A status
    mention, duplicate launch message and submission without launch add no jobs."""
    run = _run_dir(tmp_path, declared=10)
    first = [f"klt-sim-{k:04x}" for k in range(5)]
    second = [f"klt-sim-{k:04x}" for k in range(5, 10)]
    _write_round_stderr(run / "psat_sweep_match.stderr", first,
                        launched=[first[0], first[0]], mentions=[first[1]])
    _write_round_stderr(run / "psat_sweep_match.resume1.stderr", second,
                        launched=second[:3], resumed=[first[1]], mentions=[second[4]])
    _write_receipt(run, "psat_sweep_match", first[0],
                   "2026-11-21T10:00:00Z", "2026-11-21T10:05:00Z")
    _write_receipt(run, "psat_sweep_match", first[1],
                   "2026-11-21T12:00:00Z", "2026-11-21T12:05:00Z")
    _write_receipt(run, "psat_sweep_match", second[0],
                   "2026-11-21T12:00:00Z", "2026-11-21T12:05:00Z")
    _write_receipt(run, "psat_sweep_match", second[1],
                   "2026-11-21T12:00:05Z", "2026-11-21T12:05:05Z")
    _write_receipt(run, "psat_sweep_match", second[2],
                   "2026-11-21T12:00:10Z", None)                  # never completed
    out = sharded_run_md("rid", run, "psat_sweep_match",
                         {"fleet": [{"job_id": second[0]}],
                          "unlaunched_shards": 65, "resumable": True})
    assert "declares 10 shards per attempt" in out
    assert "initial: 5 submitted, 1 launch logged" in out
    assert "resume1: 5 submitted, 4 launches logged" in out
    assert "5 distinct launched job IDs" in out
    assert "first evidenced launch 2026-11-21T10:00:00Z" in out
    assert "last evidenced completion 2026-11-21T12:05:05Z" in out
    assert "7505 s" in out                      # 10:00:00 -> 12:05:05, gap included
    assert "launch-to-completion" in out        # not submit-to-terminal
    assert "no completion timestamp for 1 receipt-backed job" in out
    assert "round-local" in out and "`resumable`" in out
    assert ("`unlaunched_shards` counts shards submitted but never launched over "
            "klt's whole shard map") in out        # klt's shard map, never a round
    assert "round's tail" not in out


def test_both_helpers_scope_the_unlaunched_count_to_the_shard_map(tmp_path):
    """One record, one scope for `unlaunched_shards`: beside a null slot
    `remote_md` counts klt's shard map, and the stale-tail bullet says the same
    (issue #375). Each field is described only when the report carries it."""
    run = _run_dir(tmp_path, declared=2)
    both = {"fleet": [{"job_id": "klt-sim-0000"}, None],
            "unlaunched_shards": 3, "resumable": True}
    line, whole = remote_md(both), sharded_run_md("rid", run, "psat_sweep_match", both)
    assert "klt's shard map counts 3 shards submitted but never launched" in line
    assert "over klt's whole shard map" in whole and "`resumable` is klt's" in whole
    assert "round's tail" not in line + whole
    only_flag = {"fleet": [{"job_id": "klt-sim-0000"}, None], "resumable": True}
    whole = sharded_run_md("rid", run, "psat_sweep_match", only_flag)
    assert "`resumable` is klt's" in whole and "never launched" not in whole
    only_count = {"fleet": [{"job_id": "klt-sim-0000"}, None], "unlaunched_shards": 3}
    whole = sharded_run_md("rid", run, "psat_sweep_match", only_count)
    assert "over klt's whole shard map" in whole and "`resumable`" not in whole


def test_whole_run_provenance_names_the_null_fleet_entries(tmp_path):
    """The submitted-stamp count keeps the fleet's size: a null entry is a shard
    with no fleet block, said so, not a crash."""
    run = _run_dir(tmp_path, declared=4)
    _write_round_stderr(run / "psat_sweep_match.stderr",
                        ["klt-sim-0000", "klt-sim-0001"], launched=["klt-sim-0000"])
    fleet = [{"job_id": "klt-sim-0000",
              "client_submitted_at": "2026-12-23T22:11:38Z"}, None, None, None]
    out = sharded_run_md("rid", run, "psat_sweep_match",
                         {"fleet": fleet, "unlaunched_shards": 3, "resumable": True})
    assert ("1 of 4 final-fleet entries carry `client_submitted_at`, "
            "3 of them null (no fleet block)") in out
    assert "1 distinct launched job ID" in out


def test_a_null_slot_of_a_launched_shard_is_not_called_never_launched(tmp_path):
    """A shard still running under `--collect-partial` (or lost after launch) is
    null in `fleet` too, and klt does not count it in `unlaunched_shards`."""
    run = _run_dir(tmp_path, declared=2)
    ids = ["klt-sim-0000", "klt-sim-0001"]
    _write_round_stderr(run / "psat_sweep_match.stderr", ids, launched=ids)
    remote = {"fleet": [{"job_id": "klt-sim-0000"}, None], "resumable": True}
    fleet_line = remote_md(remote)
    whole_run = sharded_run_md("rid", run, "psat_sweep_match", remote)
    assert "1 of 2 fleet shards" in fleet_line
    assert "2 distinct launched job IDs" in whole_run
    assert "1 of them null (no fleet block)" in whole_run
    assert "never launched" not in fleet_line + whole_run


def test_missing_provenance_evidence_is_named_not_papered_over(tmp_path):
    run = _run_dir(tmp_path)
    out = sharded_run_md("rid", run, "psat_sweep_match",
                         {"fleet": [{"job_id": "klt-sim-0000"}]})
    assert "declared shards per attempt unknown" in out
    assert "no submit stderr found" in out
    assert "no timestamped launch or completion receipts" in out


def test_a_sharded_run_without_resumes_says_so(tmp_path):
    run = _run_dir(tmp_path, declared=3)
    _write_round_stderr(run / "psat_sweep_match.stderr", ["klt-sim-0000", "klt-sim-0001"],
                        launched=["klt-sim-0000"])
    out = sharded_run_md("rid", run, "psat_sweep_match", {"fleet": []})
    assert "only the initial submit log is available" in out
    assert "initial: 2 submitted, 1 launch logged" in out
    assert "1 distinct launched job ID" in out


def test_the_committed_matched_run_provenance_matches_its_artifacts():
    run = Path(__file__).resolve().parents[1] / "psat-sweep/corners/20261121-003533-b2746d0-match"
    rep = json.loads((run / "psat_sweep_match.report.json").read_text())
    remote = rep["environment"]["remote"]
    out = sharded_run_md(run.name, run, "psat_sweep_match", remote)
    assert "dry-run manifest (`hosts`) declares 261 shards per attempt" in out
    assert "8 identified attempts" in out
    counts = [(293, 91), (261, 99), (261, 83), (261, 64), (261, 102), (261, 165),
              (174, 135), (38, 39)]
    for i, (submitted, launched) in enumerate(counts):
        label = f"resume{i}" if i else "initial"
        assert f"{label}: {submitted} submitted, {launched} launches logged" in out
    assert "778 distinct launched job IDs" in out
    assert "778 in launch messages, 747 with timed receipts, 39 in final fleet" in out
    assert "2026-11-21T00:37:50Z" in out and "2026-11-21T16:02:07Z" in out
    assert "55457 s" in out and "no completion timestamp for 34 receipt-backed jobs" in out
    assert "38 of 39 final-fleet entries carry `client_submitted_at`" in out
    assert "launch-to-completion" in out
    loc = remote_md(remote)
    # Every entry has a block, so the manifest-wide `unlaunched_shards` (65 here,
    # on a completed run) must add nothing to the line.
    assert remote["unlaunched_shards"] == 65
    assert loc.startswith(
        "39 fleet shards in this report's final round (round-local); provider ")
    assert "never launched" not in loc
    assert "478 s" in loc


def test_the_committed_matched_run_does_not_scope_the_unlaunched_count_to_the_final_round():
    """The same completed resume: its final round launched 39/39 and no fleet slot
    is null, yet the report carries `unlaunched_shards: 65`. That is klt's
    shard-map count, not the final round's, and the stale-tail bullet must say so
    (issue #375) -- neither field is attributed to the final round."""
    run = Path(__file__).resolve().parents[1] / "psat-sweep/corners/20261121-003533-b2746d0-match"
    remote = json.loads((run / "psat_sweep_match.report.json").read_text())["environment"]["remote"]
    assert remote["unlaunched_shards"] == 65 and remote["resumable"] is True
    assert len(remote["fleet"]) == 39 and None not in remote["fleet"]
    out = sharded_run_md(run.name, run, "psat_sweep_match", remote)
    tail = out.split("; the final report's fleet line", 1)[1]
    assert "round's tail" not in tail and "that round" not in tail
    assert ("; `unlaunched_shards` counts shards submitted but never launched over klt's "
            "whole shard map, which can carry entries from earlier rounds, "
            "so it need not be the final round's; ") in tail
    assert ("; `resumable` is klt's incomplete, resumable signal, set for a nonzero "
            "`unlaunched_shards`, for units left unrun or for shards left unfinished, "
            "so alone it says neither which applies nor whether the whole run "
            "completed; ") in tail
    assert tail.endswith("whole-run completion is the committed corner-matrix report verdict.")
