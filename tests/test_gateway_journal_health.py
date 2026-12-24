"""ops/gateway_journal_health.py — 网关访问日志的体检(2026-12-24)。

背景:12/10–12/11 的事故里登录 598 次回 500,服务 active、端口通、导入报错有专门的行盯着,可"服务器出错"这件事
本身没有一行守着。这个脚本读 journalctl 的输出,数请求、5xx、登录结果、导入报错与堆栈,最后一行给登记表按字面比。
"""
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops"))

import gateway_journal_health as gjh  # noqa: E402

SAMPLE = """\
2026-12-24T10:00:00+0800 VM-0-8-ubuntu uvicorn[2182372]: INFO:     127.0.0.1:14626 - "POST /v1/drift_check HTTP/1.1" 401 Unauthorized
2026-12-24T10:01:00+0800 VM-0-8-ubuntu uvicorn[2182372]: INFO:     127.0.0.1:14627 - "POST /v1/auth/login HTTP/1.1" 200 OK
2026-12-24T10:02:00+0800 VM-0-8-ubuntu uvicorn[2182373]: INFO:     127.0.0.1:14628 - "GET /v1/v14/recall?q=x&top_k=3 HTTP/1.1" 200 OK
2026-12-24T10:03:00+0800 VM-0-8-ubuntu uvicorn[2182373]: ERROR:    Exception in ASGI application
  Traceback (most recent call last):
2026-12-24T10:03:01+0800 VM-0-8-ubuntu uvicorn[2182373]: INFO:     127.0.0.1:14629 - "POST /v1/auth/login HTTP/1.1" 500 Internal Server Error
2026-12-24T10:04:00+0800 VM-0-8-ubuntu uvicorn[2182373]: ModuleNotFoundError: No module named 'jose'
2026-12-24T10:05:00+0800 VM-0-8-ubuntu uvicorn[2182374]: INFO:     127.0.0.1:14630 - "POST /v1/auth/login HTTP/1.1" 401 Unauthorized
"""

CLEAN = """\
2026-12-24T10:00:00+0800 VM-0-8-ubuntu uvicorn[2182372]: INFO:     127.0.0.1:14626 - "GET /v1/v14/recall?q=x HTTP/1.1" 200 OK
2026-12-24T10:01:00+0800 VM-0-8-ubuntu uvicorn[2182372]: INFO:     127.0.0.1:14627 - "POST /v1/auth/login HTTP/1.1" 200 OK
2026-12-24T10:05:00+0800 VM-0-8-ubuntu uvicorn[2182374]: INFO:     127.0.0.1:14630 - "POST /v1/drift_check HTTP/1.1" 401 Unauthorized
"""


def test_counts_requests_errors_and_login_outcomes():
    s = gjh.summarize(io.StringIO(SAMPLE))
    assert (s["req"], s["5xx"], s["login_ok"], s["login_rej"], s["login_err"], s["nomod"], s["tb"]) == (5, 1, 1, 1, 1, 1, 1)
    assert s["first"] == "2026-12-24T10:00" and s["last"] == "2026-12-24T10:05"


def test_a_rejected_login_is_not_a_server_error_but_a_500_is():
    s = gjh.summarize(io.StringIO(CLEAN))
    assert (s["req"], s["5xx"], s["login_ok"], s["login_rej"], s["login_err"]) == (3, 0, 1, 0, 0)   # drift 401 is not a login


def test_result_line_is_ok_only_when_nothing_broke():
    ok, lines = gjh.report(io.StringIO(CLEAN))
    assert ok and lines[0] == "RESULT ok req=3 5xx=0 login=1/0/0 nomod=0 tb=0"
    assert lines[1] == "window 2026-12-24T10:00..2026-12-24T10:05"
    ok, lines = gjh.report(io.StringIO(SAMPLE))
    assert not ok and lines[0].startswith("RESULT FAIL req=5 5xx=1 login=1/1/1 nomod=1 tb=1 reason=")
    assert "5xx" in lines[0] and "nomod" in lines[0] and "tb" in lines[0] and "login_err" in lines[0]


def test_no_log_at_all_cannot_be_green():
    ok, lines = gjh.report(io.StringIO(""))
    assert not ok and lines == ["RESULT NO-DATA req=0 5xx=0 login=0/0/0 nomod=0 tb=0", "window none"]


def test_cli_reads_stdin_and_sets_the_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(CLEAN))
    assert gjh.main() == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("RESULT ok")
    monkeypatch.setattr(sys, "stdin", io.StringIO(SAMPLE))
    assert gjh.main() == 1
