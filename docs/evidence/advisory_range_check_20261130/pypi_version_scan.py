"""Inspect early published wheels (read-only): does the HTTP server module in each wheel expose the two
affected routes, and do those routes require authentication? Standard library only; nothing is executed.

Usage: python -I pypi_early_wheels.py <pypi.json> <download_dir> <version> [<version> ...]
"""
import io
import json
import re
import sys
import urllib.request
import zipfile

ROUTE = re.compile(r"@(?:app|router)\.(?:get|post)\(\s*[\"']([^\"']+)[\"']")
MODULES = ("compass_http_v09.py", "compass_http.py")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "compass-advisory-range-check/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def auth_lines(lines, start, limit=60):
    """Return the decorators and the first lines of the handler that mention identity or tokens."""
    window = lines[start:start + limit]
    return [text.strip() for text in window
            if re.search(r"Authorization|Bearer|jwt|verify|X-User-ID|X-Tenant-ID|tenant|Depends\(|_auth|require_", text, re.I)][:6]


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    data = json.load(open(argv[1], "r", encoding="utf-8"))
    for version in argv[3:]:
        files = [f for f in data["releases"][version] if f["packagetype"] == "bdist_wheel"]
        if not files:
            print(f"{version}: no wheel on PyPI")
            continue
        wheel = fetch(files[0]["url"])
        with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
            names = archive.namelist()
            for module in MODULES:
                matches = [n for n in names if n.endswith("/" + module) or n == module]
                if not matches:
                    print(f"{version}: {module} not in the wheel")
                    continue
                text = archive.read(matches[0]).decode("utf-8", "replace")
                lines = text.splitlines()
                routes = [(i, m.group(1)) for i, line in enumerate(lines) if (m := ROUTE.search(line))]
                v14 = [(i, path) for i, path in routes if "/v14/" in path]
                print(f"{version}: {matches[0]}  {len(lines)} lines, {len(routes)} routes, v14 routes: {[p for _, p in v14]}")
                for index, path in v14:
                    if path.endswith("/recall") or path.endswith("/ingest_obs"):
                        print(f"    {path}: {auth_lines(lines, index)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
