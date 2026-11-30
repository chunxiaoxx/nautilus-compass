"""Independent recomputation of one published Explicit Edit result.

Implements the published scoring method (docs/methodology.md, scoring v2) directly:
  firstExactRate = mean over tasks of (first-attempt exact passes / observations)
  finalExactRate = mean over tasks of (final exact passes / observations)
  qualityScore   = 0.75 * firstExactRate + 0.25 * finalExactRate
  coverage       = distinct tasks / declared benchmark task count
  score          = qualityScore * coverage
No model inference, no network. Reads only downloaded dataset shards.

Usage: python -I recompute_explicit_edit.py <tmp_dir> <out_json>
"""
import gzip
import hashlib
import json
import sys

tmp = sys.argv[1]
out_path = sys.argv[2]

RUN_ID = "official-36778089853-1"


def load_jsonl_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else None


# ---- load frozen inputs ----
index = json.load(open(f"{tmp}/ds/dataset-index.json", encoding="utf-8"))
run = next(r for r in index["runs"] if r["runId"] == RUN_ID)
profiles = load_jsonl_gz(f"{tmp}/ds/run/profiles.jsonl.gz")
trials = load_jsonl_gz(f"{tmp}/ds/run/trials.jsonl.gz")
rounds = load_jsonl_gz(f"{tmp}/ds/run/rounds.jsonl.gz")

benchmark_task_count = len(run["definitions"]["taskSet"]["taskIds"])
declared_tasks = set(run["definitions"]["taskSet"]["taskIds"])

# ---- shard hash verification against values published in dataset-index.json ----
local_names = {
    "profiles": "profiles",
    "configurations": "configurations",
    "trials": "trials",
    "rounds": "rounds",
    "tool-calls": "tool-calls",
}
hash_checks = {}
for name, meta in run["files"].items():
    got = sha256_file(f"{tmp}/ds/run/{local_names[name]}.jsonl.gz")
    hash_checks[name] = {"published": meta["sha256"], "downloaded": got,
                         "match": got == meta["sha256"], "bytes": meta["bytes"]}

# ---- internal consistency: trials vs rounds (both published shards) ----
rounds_by_trial = {}
for row in rounds:
    rounds_by_trial.setdefault(row["trialId"], []).append(row)

consistency = {
    "trial_count": len(trials),
    "round_count": len(rounds),
    "profile_count": len(profiles),
    "declared_task_count": benchmark_task_count,
    "distinct_tasks_observed": len({t["taskId"] for t in trials}),
    "tasks_outside_declared_set": sorted({t["taskId"] for t in trials} - declared_tasks),
    "declared_tasks_unobserved": sorted(declared_tasks - {t["taskId"] for t in trials}),
    "duplicate_trial_ids": len(trials) - len({t["trialId"] for t in trials}),
    "trial_rounds_field_matches_round_shard": 0,
    "first_exact_matches_first_round": 0,
    "final_exact_matches_any_round": 0,
}
for trial in trials:
    trial_rounds = rounds_by_trial.get(trial["trialId"], [])
    if len(trial_rounds) == trial["rounds"]:
        consistency["trial_rounds_field_matches_round_shard"] += 1
    if trial_rounds:
        first_round = min(trial_rounds, key=lambda r: r["round"])
        if trial["firstExactPassed"] == (first_round["exactPassed"] is True):
            consistency["first_exact_matches_first_round"] += 1
        if trial["finalExactPassed"] == any(r["exactPassed"] is True for r in trial_rounds):
            consistency["final_exact_matches_any_round"] += 1

# ---- scoring v2, single configuration (no filters: this config is the only evidence) ----
tasks = {}
for trial in trials:
    cell = tasks.setdefault(trial["taskId"], {"obs": 0, "first": 0, "final": 0})
    cell["obs"] += 1
    cell["first"] += 1 if trial["firstExactPassed"] is True else 0
    cell["final"] += 1 if trial["finalExactPassed"] is True else 0

first_exact_rate = mean(cell["first"] / cell["obs"] for cell in tasks.values())
final_exact_rate = mean(cell["final"] / cell["obs"] for cell in tasks.values())
quality_score = 0.75 * first_exact_rate + 0.25 * final_exact_rate
task_count = len(tasks)
coverage = task_count / benchmark_task_count
score = quality_score * coverage

# ---- per-trial efficiency aggregates from rounds (scoring script joins rounds too) ----
efficiency = {"timeouts": 0, "providerFailureTrials": 0, "recoveryRounds": 0,
              "infrastructureFailures": 0,
              "duration": {"total": 0.0, "observations": 0},
              "cost": {"total": 0.0, "observations": 0},
              "tokens": {"total": 0.0, "observations": 0}}
for trial in trials:
    trial_rounds = rounds_by_trial.get(trial["trialId"], [])
    efficiency["recoveryRounds"] += max(0, trial["rounds"] - 1)
    efficiency["infrastructureFailures"] += 1 if trial.get("infrastructureFailure") else 0
    provider_failure = any(isinstance(r.get("providerFailure"), str) for r in trial_rounds)
    efficiency["providerFailureTrials"] += 1 if provider_failure else 0
    timeouts = sum(1 for r in trial_rounds if r.get("timedOut") is True)
    efficiency["timeouts"] += timeouts
    if trial_rounds and len(trial_rounds) == trial["rounds"]:
        totals = {}
        complete_metric = True
        for field, metric in (("seconds", "duration"), ("costUsd", "cost"), ("totalTokens", "tokens")):
            values = [r.get(field) for r in trial_rounds]
            if all(isinstance(v, (int, float)) and v == v for v in values):
                totals[metric] = sum(values)
            else:
                complete_metric = False
        if complete_metric:
            for metric, total in totals.items():
                efficiency[metric]["total"] += total
                efficiency[metric]["observations"] += 1

recomputed = {
    "runId": RUN_ID,
    "firstExactRate": first_exact_rate,
    "finalExactRate": final_exact_rate,
    "recoveryGain": final_exact_rate - first_exact_rate,
    "qualityScore": quality_score,
    "coverage": coverage,
    "score": score,
    "observations": len(trials),
    "taskCount": task_count,
    "benchmarkTaskCount": benchmark_task_count,
    "complete": task_count == benchmark_task_count,
    "recoveryRounds": efficiency["recoveryRounds"],
    "timeouts": efficiency["timeouts"],
    "providerFailureTrials": efficiency["providerFailureTrials"],
    "providerFailureRate": (efficiency["providerFailureTrials"] / len(trials)) if trials else None,
    "infrastructureFailures": efficiency["infrastructureFailures"],
    "durationTotal": efficiency["duration"]["total"],
    "durationObservations": efficiency["duration"]["observations"],
    "costTotal": efficiency["cost"]["total"],
    "costObservations": efficiency["cost"]["observations"],
    "tokensTotal": efficiency["tokens"]["total"],
    "tokensObservations": efficiency["tokens"]["observations"],
    "identity": {
        "modelFamily": profiles[0]["modelFamily"],
        "harnessFamily": profiles[0]["harnessFamily"],
        "provider": profiles[0]["provider"],
        "thinking": profiles[0]["thinking"],
        "configurationHash": profiles[0]["configurationHash"],
    },
}

# ---- failed tasks detail (which tasks failed first attempt, did they recover) ----
failures = []
for trial in trials:
    if trial["firstExactPassed"] is not True or trial["finalExactPassed"] is not True:
        trial_rounds = rounds_by_trial.get(trial["trialId"], [])
        failures.append({
            "taskId": trial["taskId"],
            "firstExactPassed": trial["firstExactPassed"],
            "finalExactPassed": trial["finalExactPassed"],
            "rounds": trial["rounds"],
            "roundDifferences": [r.get("difference") for r in sorted(trial_rounds, key=lambda r: r["round"])],
        })

# ---- published row comparison ----
leaderboard = json.load(open(f"{tmp}/ds/leaderboard.json", encoding="utf-8"))
published_rows = [r for r in leaderboard["rows"] if RUN_ID in r.get("runIds", [])]
comparison = {}
if len(published_rows) == 1:
    pub = published_rows[0]
    pairs = [
        ("firstExactRate", recomputed["firstExactRate"], pub["firstExactRate"]),
        ("finalExactRate", recomputed["finalExactRate"], pub["finalExactRate"]),
        ("recoveryGain", recomputed["recoveryGain"], pub["recoveryGain"]),
        ("qualityScore", recomputed["qualityScore"], pub["qualityScore"]),
        ("coverage", recomputed["coverage"], pub["coverage"]),
        ("score", recomputed["score"], pub["score"]),
        ("observations", recomputed["observations"], pub["observations"]),
        ("taskCount", recomputed["taskCount"], pub["taskCount"]),
        ("benchmarkTaskCount", recomputed["benchmarkTaskCount"], pub["benchmarkTaskCount"]),
        ("recoveryRounds", recomputed["recoveryRounds"], pub["recoveryRounds"]),
        ("providerFailureTrials", recomputed["providerFailureTrials"], pub["providerFailureTrials"]),
        ("providerFailureRate", recomputed["providerFailureRate"], pub["providerFailureRate"]),
        ("complete", recomputed["complete"], pub["complete"]),
        ("duration.total", recomputed["durationTotal"], pub["duration"]["total"]),
        ("duration.observations", recomputed["durationObservations"], pub["duration"]["observations"]),
        ("cost.total", recomputed["costTotal"], pub["cost"]["total"]),
        ("cost.observations", recomputed["costObservations"], pub["cost"]["observations"]),
        ("tokens.total", recomputed["tokensTotal"], pub["tokens"]["total"]),
        ("tokens.observations", recomputed["tokensObservations"], pub["tokens"]["observations"]),
    ]
    for field, mine, theirs in pairs:
        if isinstance(mine, (int, float)) and not isinstance(mine, bool) and not isinstance(theirs, bool):
            match = abs(float(mine) - float(theirs)) <= 1e-9 * max(1.0, abs(float(theirs)))
        else:
            match = mine == theirs
        comparison[field] = {"recomputed": mine, "published": theirs, "match": match}
else:
    comparison["error"] = "expected exactly 1 published leaderboard row, found %d" % len(published_rows)

result = {
    "runId": RUN_ID,
    "datasetRevision": "d3be37263882637bde20ec43495c532336bf6456",
    "hashChecks": hash_checks,
    "consistency": consistency,
    "recomputed": recomputed,
    "failedTasks": failures,
    "comparison": comparison,
    "verdict": {
        "all_hashes_match": all(v["match"] for v in hash_checks.values()),
        "all_consistency_checks_pass": (
            consistency["trial_rounds_field_matches_round_shard"] == len(trials)
            and consistency["first_exact_matches_first_round"] == len(trials)
            and consistency["final_exact_matches_any_round"] == len(trials)
            and consistency["distinct_tasks_observed"] == benchmark_task_count
            and not consistency["tasks_outside_declared_set"]
            and not consistency["declared_tasks_unobserved"]
            and consistency["duplicate_trial_ids"] == 0
        ),
        "all_field_comparisons_match": (
            len(comparison) > 0 and all(v.get("match") is True for v in comparison.values() if isinstance(v, dict))
        ),
    },
}

with open(out_path, "w", encoding="utf-8") as handle:
    json.dump(result, handle, indent=1, ensure_ascii=False)

print(json.dumps(result["verdict"], indent=1))
print("failed tasks:", json.dumps(failures))
for field, item in comparison.items():
    if isinstance(item, dict):
        flag = "OK " if item["match"] else "DIFF"
        print("%s %s: recomputed=%r published=%r" % (flag, field, item["recomputed"], item["published"]))
