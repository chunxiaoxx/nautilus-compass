"""Build the shareable record of the 2026-12-05 blind verification test from the raw evidence files.

Raw evidence (kept outside the repository) contains each job's status token; this script copies only the
verdict fields and the relay's per-request counters. Usage: python -I build_record.py <raw evidence dir> <output dir>
Writes results.json and relay_requests.txt (one JSON object per line; the repository ignores *.jsonl).
"""
import collections
import datetime
import json
import pathlib
import sys

RUNS = [  # file stem, run label, scenario, relay output cap, job window (China time) used to select relay chat requests
    ("a1", "a1", "a", 2048, "18:47:20", "18:49:40"),
    ("a1b", "a1'", "a", 5120, "18:57:30", "19:00:20"),
    ("b1", "b1", "b", 5120, "19:02:20", "19:04:55"),
    ("c1", "c1", "c", 5120, "19:05:05", "19:08:10"),
    ("a2", "a2", "a", 5120, "19:08:15", "19:10:59"),
    ("b2", "b2", "b", 5120, "19:11:00", "19:13:33"),
    ("c2", "c2", "c", 5120, "19:13:45", "19:15:12"),
    ("a3", "a3", "a", 5120, "19:16:18", "19:18:55"),
    ("b3", "b3", "b", 5120, "19:19:00", "19:22:08"),
    ("c3", "c3", "c", 5120, "19:22:15", "19:24:45"),
]
SECRET_KEYS = ("status_token", "api_key", "upstream_key", "token", "authorization")


def when(stamp):
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def load_lines(path):
    rows = []
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def assert_no_secrets(node, where="root"):
    if isinstance(node, dict):
        for key, value in node.items():
            assert key.lower() not in SECRET_KEYS, f"secret-looking key {key!r} at {where}"
            assert_no_secrets(value, f"{where}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            assert_no_secrets(value, f"{where}[{index}]")


def main():
    raw, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    relay = load_lines(raw / "relay_log_a1.jsonl") + load_lines(raw / "relay_log.jsonl")
    day = "2026-12-05"
    results = []
    for stem, label, scenario, cap, start, end in RUNS:
        evidence = json.loads((raw / f"{stem}.json").read_text(encoding="utf-8"))
        item = evidence["job"]["items"][0]
        report = item["report"]
        check = next((entry for entry in item.get("evidence") or [] if entry.get("evidence_key") == "fingerprint_identity"), {})
        payload = check.get("public_payload_json") or {}
        ranked = (payload.get("attribution") or {}).get("ranked") or []
        window_start = datetime.datetime.fromisoformat(f"{day}T{start}+08:00")
        window_end = datetime.datetime.fromisoformat(f"{day}T{end}+08:00")
        chat = [row for row in relay if row.get("kind") == "chat" and window_start <= when(row["ts"]) <= window_end]
        finishes = collections.Counter(row.get("finish") for row in chat)
        results.append({
            "run": label, "scenario": scenario, "advertised": evidence["advertised"], "endpoint_url": evidence["endpoint_url"],
            "relay_output_cap": cap, "job_id": item["id"], "tracking_id": item["tracking_id"], "state": item["state"],
            "started_at": item["started_at"], "finished_at": item["finished_at"],
            "report": {key: report.get(key) for key in ("report_id", "title", "conclusion", "result_code", "result_explanation", "risk_level",
                                                        "confidence_level", "sample_count", "public_status", "duration_seconds", "token_usage_observed")},
            "identity_check": {
                "verdict": payload.get("verdict"), "reason": payload.get("reason"),
                "brand_consistency": payload.get("brand_consistency"), "model_consistency": payload.get("model_consistency"),
                "claimed_brand_name": payload.get("claimed_brand_name"), "valid_answer_count": payload.get("valid_answer_count"),
                "sample_count": payload.get("sample_count"), "answers_matching": payload.get("answers_matching"),
                "matched_model": payload.get("matched_model"), "attribution_top5": ranked[:5]},
            "relay": {"chat_requests": len(chat), "finish_stop": finishes.get("stop", 0), "finish_length": finishes.get("length", 0),
                      "prompt_tokens": sum(row.get("prompt_tokens") or 0 for row in chat),
                      "completion_tokens": sum(row.get("completion_tokens") or 0 for row in chat)},
        })
    request_rows = [{key: row.get(key) for key in ("ts", "method", "path", "scenario", "kind", "status", "prompt_tokens", "completion_tokens", "ms", "finish")}
                    if "method" in row else {"ts": row.get("ts"), "event": row.get("event"), "port": row.get("port")}
                    for row in relay]
    record = {
        "schema": "verify-lab-record/v1",
        "what": "Blind verification test submitted to mozhenzhen.com on 2026-12-05: three relay scenarios, three runs each, plus one earlier run of scenario a under a smaller output cap. Judgements and numbers are the verifier's; relay counters are ours.",
        "verifier": "https://mozhenzhen.com, mode quick (mzz.fingerprint.identity, rule version 2026-09-24.fingerprint.v1)",
        "endpoint_host": "compass.nautilus.social (temporary route /verify-lab/<scenario>/v1, removed after the test)",
        "scenarios": {"a": "advertised glm-5.3, upstream official glm-5.3, passthrough",
                      "b": "advertised glm-5.3, upstream official glm-5.3-flash, model label in answers rewritten to glm-5.3",
                      "c": "advertised gpt-6.1-sol, upstream official glm-5.3-flash"},
        "plan_and_criteria": "docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md, sections 9, 9-2 and 10",
        "runs": results,
    }
    assert_no_secrets(record)
    assert_no_secrets(request_rows)
    (out / "results.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    (out / "relay_requests.txt").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in request_rows), encoding="utf-8", newline="\n")
    total_completion = sum(run["relay"]["completion_tokens"] for run in results)
    total_prompt = sum(run["relay"]["prompt_tokens"] for run in results)
    print(f"runs: {len(results)} | relay rows: {len(request_rows)} | chat requests: {sum(run['relay']['chat_requests'] for run in results)}")
    print(f"tokens: prompt {total_prompt}, completion {total_completion}")
    for run in results:
        print(f"  {run['run']:<4} cap {run['relay_output_cap']} {run['report']['conclusion']} | relay chat {run['relay']['chat_requests']} "
              f"stop {run['relay']['finish_stop']} length {run['relay']['finish_length']} | completion {run['relay']['completion_tokens']}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
