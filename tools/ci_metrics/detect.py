"""One-shot deterministic control-band exercise; stdout only, no network/tools.

Thresholds produce recommendations, never commands. No report establishes that a
baseline is statistically valid for production, or that an anomaly is a bug.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics


def _number(value, name, *, positive=False, maximum=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(name + " must be a finite number")
    if value < 0 or (positive and value == 0) or (maximum is not None and value > maximum):
        raise ValueError(name + " is outside its allowed range")
    return float(value)


def _policy(policy):
    if not isinstance(policy, dict) or type(policy.get("schema_version")) is not int or policy["schema_version"] != 1:
        raise ValueError("unsupported policy schema")
    if policy.get("metric") != "job_duration_seconds":
        raise ValueError("unsupported metric")
    try:
        baseline, thresholds, responses, safety = (
            policy[k] for k in ("baseline", "thresholds", "response_policy", "safety"))
        minimum = baseline["min_samples"]
        if type(minimum) is not int or minimum < 3:
            raise ValueError("min_samples must be an integer >= 3")
        floor = _number(baseline["sigma_floor_seconds"], "sigma floor", positive=True)
        fraction = _number(baseline["sigma_floor_fraction_of_mean"], "relative sigma floor", maximum=1)
        maximum = _number(baseline["max_duration_seconds"], "maximum duration", positive=True, maximum=604800)
        if floor > maximum:
            raise ValueError("sigma floor must not exceed maximum duration")
        if baseline.get("frozen") is not True or baseline.get("eligible_conclusions") != ["success"]:
            raise ValueError("baseline must remain frozen and use successful jobs only")
        bands = [_number(thresholds[k], k, positive=True, maximum=100)
                 for k in ("log", "read_only_diagnosis", "intent_draft")]
        if not bands[0] < bands[1] < bands[2] or thresholds["direction"] != "two_sided":
            raise ValueError("ordered two-sided thresholds are required")
        allowed = {
            "0": {"none"}, "1": {"log"},
            "2": {"log", "read_only_diagnosis"},
            "3": {"log", "read_only_diagnosis", "intent_draft_proposal"},
        }
        if set(responses) != set(allowed) or any(responses[k] not in allowed[k] for k in allowed):
            raise ValueError("unsupported response policy")
        if safety["automatic_execution"] is not False or safety["human_approval_required"] is not True:
            raise ValueError("automatic execution/approval is forbidden")
    except (KeyError, TypeError) as exc:
        raise ValueError("malformed policy") from exc
    return minimum, floor, fraction, maximum, bands, responses


def _identity_rows(dataset):
    cohort = dataset.get("cohort")
    required = {"workflow", "job", "runner", "event", "runtime"}
    if not isinstance(cohort, dict) or set(cohort) != required:
        raise ValueError("explicit workflow/job/runner/event/runtime cohort required")
    if any(not isinstance(v, str) or not v.strip() for v in cohort.values()):
        raise ValueError("cohort values must be nonempty strings")
    identities, jobs = set(), set()
    for key in ("baseline", "observations"):
        if not isinstance(dataset.get(key), list):
            raise ValueError(key + " must be a list")
        for row in dataset[key]:
            if not isinstance(row, dict):
                raise ValueError("measurement must be an object")
            kind = dataset["data_kind"]
            source = row.get("source", "synthetic" if kind == "synthetic" else None)
            if source not in {"synthetic", "github"}:
                raise ValueError("measurement provenance label required")
            if (kind == "real_github" and source != "github") or (kind == "synthetic" and source != "synthetic"):
                raise ValueError("dataset and measurement provenance labels conflict")
            identity = row.get("id")
            if not isinstance(identity, str) or not identity.strip():
                raise ValueError("measurement id required")
            if identity in identities:
                raise ValueError("duplicate measurement or baseline/observation overlap")
            identities.add(identity)
            provenance = ("run_id", "run_attempt", "job_id")
            if source == "github" and not all(k in row for k in provenance):
                raise ValueError("GitHub measurements require complete run/attempt/job provenance")
            if any(k in row for k in provenance):
                job = tuple(row.get(k) for k in provenance)
                if any(type(value) is not int or value <= 0 for value in job):
                    raise ValueError("complete positive GitHub run/attempt/job identity required")
                if job in jobs:
                    raise ValueError("duplicate GitHub job measurement")
                jobs.add(job)
            if row.get("cohort", cohort) != cohort:
                raise ValueError("mixed cohorts are not comparable")
            if not isinstance(row.get("status"), str) or not isinstance(row.get("conclusion"), str):
                raise ValueError("explicit measurement status/conclusion required")
    return cohort


def analyze(dataset, policy):
    """Return a deterministic report; neither argument is changed."""
    minimum, floor, fraction, maximum, bands, responses = _policy(policy)
    if not isinstance(dataset, dict) or type(dataset.get("schema_version")) is not int or dataset["schema_version"] != 1:
        raise ValueError("unsupported dataset schema")
    kind = dataset.get("data_kind")
    if kind not in {"real_github", "synthetic", "mixed_retrospective"}:
        raise ValueError("explicit real/synthetic/retrospective data label required")
    if dataset.get("metric", "job_duration_seconds") != policy["metric"]:
        raise ValueError("metric mismatch")
    cohort = _identity_rows(dataset)
    samples = []
    excluded = 0
    for row in dataset["baseline"]:
        if row["status"] != "completed" or row["conclusion"] != "success" or row.get("duration_seconds") is None:
            excluded += 1
            continue
        samples.append(_number(row["duration_seconds"], "baseline duration", maximum=maximum))
    # Validate eligible observations even during cold start. Missing/skipped
    # measurements remain unavailable; they are not numeric anomalies.
    observations = {}
    for row in dataset["observations"]:
        if row["status"] == "completed" and row["conclusion"] in {"success", "failure", "timed_out"} and row.get("duration_seconds") is not None:
            observations[row["id"]] = _number(row["duration_seconds"], "observation duration", maximum=maximum)
    report = {
        "schema_version": 1, "status": "INSUFFICIENT_BASELINE",
        "metric": policy["metric"], "data_kind": kind, "cohort": dict(cohort),
        "production_monitoring_ready": False, "action": "log", "signals": [],
        "policy_sha256": hashlib.sha256(json.dumps(policy, sort_keys=True, allow_nan=False).encode()).hexdigest(),
        "baseline": {"sample_count": len(samples), "min_samples": minimum,
                     "excluded_samples": excluded, "frozen": True},
    }
    if len(samples) < minimum:
        report["reason"] = "insufficient comparable successful measurements"
        return report
    mean = statistics.mean(samples)
    sigma = statistics.stdev(samples)
    effective = max(sigma, floor, abs(mean) * fraction)
    report["baseline"].update({
        "mean_seconds": mean, "sample_sigma_seconds": sigma,
        "effective_sigma_seconds": effective, "scale_is_floored": effective > sigma,
        "limits_seconds": {
            str(level): {"lower": max(0.0, mean - multiplier * effective),
                         "upper": mean + multiplier * effective}
            for level, multiplier in enumerate(bands, 1)
        },
    })
    report["status"] = "ANALYZED" if dataset["observations"] else "NO_OBSERVATIONS"
    report["action"] = "none"
    for row in dataset["observations"]:
        signal = {
            "id": row["id"], "status": "DATA_UNAVAILABLE", "band": None,
            "action": "log", "execution_allowed": False, "human_approval_required": True,
        }
        if row["id"] not in observations:
            signal["reason"] = "missing/incomplete/ineligible measurement"
        else:
            value = observations[row["id"]]
            signed = (value - mean) / effective
            band = sum(abs(signed) >= boundary for boundary in bands)
            signal.update(status="SCORED", duration_seconds=value, signed_sigma=signed,
                          band=band, action=responses[str(band)],
                          direction="high" if signed > 0 else "low" if signed < 0 else "center")
        report["signals"].append(signal)
    priority = {"none": 0, "log": 1, "read_only_diagnosis": 2, "intent_draft_proposal": 3}
    report["action"] = max((s["action"] for s in report["signals"]), key=priority.get, default="none")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--policy", type=Path, default=Path(__file__).with_name("policy.json"))
    args = parser.parse_args(argv)
    try:
        dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
        policy = json.loads(args.policy.read_text(encoding="utf-8"))
        report = analyze(dataset, policy)
    except (OSError, ValueError, TypeError, OverflowError, statistics.StatisticsError) as exc:
        # Do not echo arbitrary file contents or paths into the report.
        detail = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else type(exc).__name__
        print(json.dumps({"status": "ERROR", "error": detail, "execution_allowed": False}))
        return 2
    print(json.dumps(report, indent=2, allow_nan=False))
    return 3 if report["status"] in {"INSUFFICIENT_BASELINE", "NO_OBSERVATIONS"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
