"""ops/cloud_import_health.py — 云端常驻服务的"重启后还起得起来"体检。

2026-12-11:云机 ubuntu 的 Python 用户站点目录被整棵删除后按另一份清单重装,compass 独有的四个包丢了,
在跑的服务靠内存里的旧包照常应答,端口探活全绿。这个脚本沿本仓的导入图(惰性导入也算)把第三方包
在全新的解释器里逐个定位,缺口要在审计席变红,而不是等下一次重启。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops"))

import cloud_import_health as cih  # noqa: E402


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


UNIT = r"""
[Unit]
Description=example
[Service]
WorkingDirectory={root}
EnvironmentFile=/etc/compass/x.env
ExecStart=
ExecStart=/usr/bin/python3 -m uvicorn mcp_http_server:app --host 127.0.0.1 --port 8097 --workers 2 \
    --log-level warning
Restart=always
"""


def test_walk_follows_local_imports_and_collects_third_party_including_lazy_ones(tmp_path):
    root = tmp_path / "repo"
    write(root / "a.py", "import json\nfrom os import path\nimport sibling\nfrom .pkg import mod\n"
                         "def later():\n    import rank_bm25\n")
    write(root / "sibling.py", "import psutil\n")
    write(root / "pkg" / "__init__.py", "")
    write(root / "pkg" / "mod.py", "import inotify_simple\nfrom ..other import thing\n")
    write(root / "other.py", "import sys\n")

    files, third, optional = cih.walk(root / "a.py", [root, root / "ops", root / "tools"])

    assert {f.relative_to(root).as_posix() for f in files} == {"a.py", "sibling.py", "pkg/__init__.py", "pkg/mod.py", "other.py"}
    assert third == {"rank_bm25", "psutil", "inotify_simple"}          # json / os / sys are stdlib
    assert optional == set()


def test_a_relative_import_that_resolves_nowhere_is_not_called_third_party(tmp_path):
    write(tmp_path / "a.py", "from . import missing_sibling\n")

    _, third, _ = cih.walk(tmp_path / "a.py", [tmp_path])

    assert third == set()


def test_an_import_inside_try_except_is_reported_as_optional_not_required(tmp_path):
    write(tmp_path / "a.py", "try:\n    import inotify_simple\nexcept ImportError:\n    inotify_simple = None\n"
                             "try:\n    import rank_bm25\nexcept ValueError:\n    pass\nimport psutil\n")

    files, third, optional = cih.walk(tmp_path / "a.py", [tmp_path])

    assert optional == {"inotify_simple"}                             # only the ImportError-guarded one
    assert third == {"rank_bm25", "psutil"}


def test_entry_from_unit_reads_uvicorn_module_script_and_dash_m_forms(tmp_path):
    root = tmp_path
    uvicorn = cih.entry_from_unit(UNIT.format(root=root), root)
    assert uvicorn == (root / "mcp_http_server.py", root)

    script = cih.entry_from_unit("ExecStart=/usr/bin/python3 /home/u/repo/mcp_server.py --port 9877\n", root)
    assert script == (Path("/home/u/repo/mcp_server.py"), root)

    module = cih.entry_from_unit("WorkingDirectory=/home/u/repo\nExecStart=/usr/bin/python3 -m mcp_durable.watchdog\n", root)
    assert module == (Path("/home/u/repo/mcp_durable/watchdog.py"), Path("/home/u/repo"))

    bare = cih.entry_from_unit("WorkingDirectory=/home/u/compass\nExecStart=/usr/local/bin/uvicorn compass_http_v09:app --port 8770\n", root)
    assert bare == (Path("/home/u/compass/compass_http_v09.py"), Path("/home/u/compass"))

    assert cih.entry_from_unit("ExecStart=/home/u/repo/ops/start.sh\n", root) is None   # a shell wrapper is not ours to judge
    assert cih.entry_from_unit("ExecStart=\n", root) is None


def test_cron_entries_take_every_python_file_named_on_a_non_comment_line(tmp_path):
    text = "# 0 * * * * python3 ops/skip.py\n30 8 * * * cd /x && python3 ops/a2a_pilot_daily.sh; /usr/bin/python3 /abs/run.py\n"

    found = cih.cron_entries(text, tmp_path)

    assert found == {"crontab: run.py": Path("/abs/run.py")}           # a .sh wrapper is not a Python entry


def test_discover_reads_units_and_the_crontab(tmp_path):
    root, units = tmp_path / "repo", tmp_path / "units"
    write(root / "mcp_http_server.py", "import json\n")
    write(root / "tools" / "judge_status_api.py", "import json\n")
    write(units / "compass-mcp-http.service", UNIT.format(root=root))
    write(units / "compass-mcp-http.service.bak-20261123", UNIT.format(root=root))
    write(units / "compass-judge-status.service", f"ExecStart=/usr/bin/python3 {root}/tools/judge_status_api.py\n")

    found = cih.discover(root, units, cron_text="0 9 * * * python3 ops/daily.py\n")

    assert set(found) == {"compass-mcp-http.service", "compass-judge-status.service", "crontab: daily.py"}
    assert found["crontab: daily.py"] == (root / "ops/daily.py", root)


def test_locate_asks_a_fresh_interpreter(tmp_path):
    found = cih.locate(["json", "definitely_not_a_module_qzx_9"], [tmp_path])

    assert found["json"] == "ok"
    assert found["definitely_not_a_module_qzx_9"] == "MISSING"


def test_report_counts_gaps_once_per_entry_and_ends_with_the_result_line(tmp_path):
    write(tmp_path / "repo" / "mcp_http_server.py", "import compass_no_such_pkg_one\nimport json\n")
    write(tmp_path / "repo" / "daemon.py", "import compass_no_such_pkg_one\nimport compass_no_such_pkg_two\n")
    entries = {"a.service": (tmp_path / "repo" / "mcp_http_server.py", tmp_path / "repo"),
               "b.service": (tmp_path / "repo" / "daemon.py", tmp_path / "repo")}

    lines = cih.report(entries)
    broken = [line for line in lines if line.startswith(("a.service", "b.service"))]

    assert lines[-1] == "RESULT BROKEN entries=2 problems=3"
    assert broken == ["a.service: 1 local files, 1 third-party imports -> compass_no_such_pkg_one=MISSING",
                      "b.service: 1 local files, 2 third-party imports -> compass_no_such_pkg_one=MISSING, compass_no_such_pkg_two=MISSING"]


def test_report_lists_an_entry_whose_file_is_gone_on_disk(tmp_path):
    entry = tmp_path / "repo" / "vanished.py"

    lines = cih.report({"gone.service": (entry, tmp_path / "repo")})

    assert lines == [f"gone.service: 入口不在磁盘上 {entry}", "RESULT BROKEN entries=1 problems=1"]


def test_report_is_ok_when_everything_resolves_and_says_so_when_nothing_is_scheduled(tmp_path):
    write(tmp_path / "repo" / "x.py", "import json\nimport http.server\n")

    assert cih.report({"x.service": (tmp_path / "repo" / "x.py", tmp_path / "repo")})[-1] == "RESULT ok entries=1 problems=0"
    assert cih.report({})[-1] == "RESULT NO-ENTRIES"
