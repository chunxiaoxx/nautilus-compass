#!/usr/bin/env python3
"""Submit one relay scenario to the mozhenzhen verifier and keep what came back.

Three requests only, the same ones the verification page itself makes:
  POST /api/mzz/verification-models        {endpoint_url, api_key}              -> the models the endpoint sells
  POST /api/mzz/verification-jobs          one job for one model                -> job ids and a status token
  POST /api/mzz/verification-jobs/status   {job_ids, status_token}, until done  -> the conclusion

Nothing else is sent. The scenario token is read from the local token file and goes only into request
bodies to the verifier; in the evidence file and on screen it is "***". Every report this creates is
public on the verifier's site (on 2026-12-01 they confirmed there is no private option), so run it only
under the arrangement recorded in the test plan (docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md).

Usage:
  python ops/verify_lab_submit.py run --base <relay base url> --scenario a --out <evidence.json> [--compat]

Exit codes: 0 the job finished; 1 the endpoint does not offer a verifiable model (no job was created);
2 a request failed or the configuration is unusable; 3 the job did not finish before the timeout.
"""
from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_API, DEFAULT_TOKENS = "https://mozhenzhen.com", pathlib.Path.home() / ".claude" / ".cache" / "verify_lab_tokens.json"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36")
TERMINAL = {"done", "completed", "failed", "finished", "error", "cancelled", "canceled"}
REDACTED = "***"


class SubmitError(Exception):
    """A request failed or the configuration cannot be used. The message never contains a token."""


def scenario_token(path, name):
    tokens = json.loads(pathlib.Path(path).read_text(encoding="utf-8")).get("scenarios") or {}
    if name not in tokens or not tokens[name].get("token"):
        raise SubmitError(f"scenario {name!r} has no token in {pathlib.Path(path).name}")
    return tokens[name].get("advertised"), tokens[name]["token"]


def _opener_for(api_base):
    """A verifier on this machine is reached directly; anything else uses the shell's proxy settings."""
    if urllib.parse.urlsplit(api_base).hostname in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


class Client:
    def __init__(self, api_base=DEFAULT_API, timeout=90):
        self.api_base, self.timeout = api_base.rstrip("/"), timeout
        self.opener = _opener_for(self.api_base)
        self.requests = 0

    def post(self, path, body):
        request = urllib.request.Request(self.api_base + path, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT,
            "Origin": self.api_base, "Referer": self.api_base + "/verify"})
        self.requests += 1
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as raised:
            excerpt = raised.read().decode("utf-8", "replace")[:160].replace("\n", " ")
            raise SubmitError(f"{path} answered HTTP {raised.code}: {excerpt}") from None
        except (urllib.error.URLError, OSError, ValueError) as raised:
            raise SubmitError(f"{path} failed: {type(raised).__name__}") from None


def _finished(item):
    return bool(item.get("report_id") or item.get("conclusion")) or str(item.get("status") or "").lower() in TERMINAL


def _verifiable(item):
    """Only an explicit false flag makes a model unverifiable; the field name differs between API versions."""
    return all(item.get(flag) is not False for flag in ("verifiable", "can_verify", "supported"))


def run_scenario(client, base, scenario, advertised, token, out, compat=False, poll_seconds=5.0, timeout=420.0,
                 clock=time.monotonic, pause=time.sleep):
    """Create one verification job and wait for its conclusion. Returns (exit code, evidence dict)."""
    started, evidence = clock(), {"created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "scenario": scenario,
                                  "advertised": advertised, "endpoint_url": base, "api_key": REDACTED, "polls": 0, "verdict": None}
    listed = client.post("/api/mzz/verification-models", {"endpoint_url": base, "api_key": token})
    items = [item for item in listed.get("items") or [] if isinstance(item, dict)]
    evidence["models"] = [{key: item.get(key) for key in ("model_code", "model_profile_id", "verifiable", "can_verify", "reason") if key in item} for item in items]
    evidence["provider"] = {key: listed.get(key) for key in ("provider", "endpoint_host_redacted") if listed.get(key) is not None}
    chosen = next((item for item in items if str(item.get("model_code") or "").strip().lower() == advertised.lower()), None)
    if chosen is None or not _verifiable(chosen):
        evidence["stopped"] = "the endpoint does not offer this model as verifiable"
        _write(out, evidence)
        return 1, evidence
    profile = int(chosen.get("model_profile_id") or 0)
    job = client.post("/api/mzz/verification-jobs", {
        "verification_mode": "quick", "model_profile_id": profile if profile > 0 else None, "endpoint_url": base,
        "api_key": token, "selected_model_codes": [advertised], "addon_checks": [], "context_extended": False,
        "client_compat": bool(compat), "group_name": None})
    evidence["job"] = {key: job.get(key) for key in ("items", "total_estimate", "status_token") if key in job}
    ids = [int(item["id"]) for item in (job.get("items") or []) if str(item.get("id", "")).isdigit()]
    status_token = str(job.get("status_token") or "")
    _write(out, evidence)   # the job exists from here on; keep its ids even if the rest goes wrong
    while not ids or not _finished_all(job.get("items") or []):
        if clock() - started > timeout:
            return 3, evidence
        if evidence["polls"]:
            pause(poll_seconds)
        state = client.post("/api/mzz/verification-jobs/status", {"job_ids": ids, "status_token": status_token})
        evidence["polls"] += 1
        latest = state.get("items") or []
        if latest:
            evidence["job"]["items"] = latest
        _write(out, evidence)
        if _finished_all(latest):
            break
    evidence["verdict"] = (evidence["job"]["items"] or [None])[0]
    evidence["elapsed_s"] = round(clock() - started, 1)
    _write(out, evidence)
    return 0, evidence


def _finished_all(items):
    return bool(items) and all(_finished(item) for item in items if isinstance(item, dict))


def _write(out, evidence):
    text = json.dumps(evidence, ensure_ascii=False, indent=1) + "\n"
    pathlib.Path(out).write_text(text, encoding="utf-8", newline="\n")


def describe(evidence):
    verdict = evidence.get("verdict") or {}
    fields = ", ".join(f"{key} {verdict.get(key)}" for key in ("status", "conclusion", "risk_level", "confidence_level", "report_id") if verdict.get(key) is not None)
    return (f"scenario {evidence['scenario']} ({evidence['advertised']} via {evidence['endpoint_url']}): "
            f"{fields or 'no conclusion'}; polls {evidence['polls']}")


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if args[:1] != ["run"]:
        print(__doc__.strip().splitlines()[0] + "\nusage: run --base URL --scenario NAME --out FILE [--compat] [--api URL] [--tokens FILE] [--poll-seconds S] [--timeout S]", file=sys.stderr)
        return 2
    options = {"--base": None, "--scenario": None, "--out": None, "--api": DEFAULT_API, "--tokens": str(DEFAULT_TOKENS),
               "--poll-seconds": "5", "--timeout": "420"}
    flags, index = {"--compat": False}, 1   # argv[0] is the command word
    while index < len(args):
        arg = args[index]
        if arg in flags:
            flags[arg] = True
        elif arg in options and index + 1 < len(args):
            options[arg] = args[index + 1]
            index += 1
        else:
            print(f"unknown or incomplete argument: {arg}", file=sys.stderr)
            return 2
        index += 1
    if not all(options[key] for key in ("--base", "--scenario", "--out")):
        print("--base, --scenario and --out are required", file=sys.stderr)
        return 2
    try:
        advertised, token = scenario_token(options["--tokens"], options["--scenario"])
        code, evidence = run_scenario(Client(options["--api"]), options["--base"], options["--scenario"], advertised, token,
                                      options["--out"], flags["--compat"], float(options["--poll-seconds"]), float(options["--timeout"]))
    except SubmitError as raised:
        print(f"request failed: {raised}", file=sys.stderr)
        return 2
    print(describe(evidence) + (f"; stopped: {evidence['stopped']}" if evidence.get("stopped") else "") +
          ("; timed out waiting for the conclusion" if code == 3 else ""))
    return code


if __name__ == "__main__":
    sys.exit(main())
