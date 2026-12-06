"""smithery.yaml — the configuration Smithery uses to start the server — must only use what the server understands.

2026-12-06 实测:the file (written 2026-09-09) started `compass-mcp --project <dir>` and set COMPASS_HOSTED_URL.
The server has no `--project` argument (`compass-mcp --project x` exits 2: unrecognized arguments) and never
reads COMPASS_HOSTED_URL. So anyone who filled in the project box on Smithery got a server that would not start,
and the "hosted endpoint" box did nothing. This runs the file's own command function under node with every
configuration option filled in, and checks each argument and environment variable against the server's source.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent


def _server_source() -> str:
    return (REPO / "mcp_server.py").read_text(encoding="utf-8")


def _start_command(config: dict) -> dict:
    """What smithery.yaml's commandFunction returns for a configuration."""
    spec = yaml.safe_load((REPO / "smithery.yaml").read_text(encoding="utf-8"))["startCommand"]
    assert spec["type"] == "stdio"
    script = f"const start = {spec['commandFunction'].strip()}; console.log(JSON.stringify(start({json.dumps(config, ensure_ascii=False)})));"
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def filled() -> dict:
    spec = yaml.safe_load((REPO / "smithery.yaml").read_text(encoding="utf-8"))["startCommand"]
    return {key: "demo" for key in spec["configSchema"]["properties"]}


def test_with_nothing_configured_the_server_starts_plain():
    if shutil.which("node") is None:
        pytest.skip("node is not available on this machine")
    assert _start_command({}) == {"command": "compass-mcp", "args": [], "env": {}}


def test_every_option_maps_to_something_the_server_understands(filled):
    if shutil.which("node") is None:
        pytest.skip("node is not available on this machine")
    start = _start_command(filled)
    source = _server_source()
    accepted = set(re.findall(r'add_argument\("--([\w-]+)"', source))
    unknown = [arg for arg in start.get("args", []) if str(arg).startswith("--") and str(arg)[2:] not in accepted]
    assert not unknown, f"smithery.yaml passes arguments the server does not accept: {unknown}"
    read = set(re.findall(r'environ\.get\("([A-Z_]+)"', source))
    ignored = sorted(key for key in start.get("env", {}) if key not in read)
    assert not ignored, f"smithery.yaml sets environment variables the server never reads: {ignored}"
