"""飞书发消息与读回(ops/feishu_read_via_cloud.py 的 send-text / recent)· 2026-11-30。

背景:用户要求外部对接待办推送到飞书(2026-11-26 "要推送"),并纠正过"不要向我要 webhook,现成工具一直都有"。
本文件把发送通路钉住:本机只负责组装 payload 与调用 ssh;远端那段代码在本测试里原样执行,网络换成假的。
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHAT = "oc_c9fbb71be60e8d64fb0c854078b05847"
SECRET = "sec_fake_do_not_print"


def _load():
    spec = importlib.util.spec_from_file_location("feishu_via_cloud_under_test",
                                                  ROOT / "ops" / "feishu_read_via_cloud.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fake_cloud(tmp_path, monkeypatch):
    """截住 ssh:不连云端,而是在本机执行远端代码,urllib 换成会记录请求的假实现。api_code 可改出失败响应。"""
    module = _load()
    vault = tmp_path / "vault.env"
    vault.write_text(f"FEISHU_APP_ID=cli_fake\nFEISHU_APP_SECRET={SECRET}\n", encoding="utf-8")
    monkeypatch.setattr(module, "VAULT", vault)
    monkeypatch.delenv("COMPASS_FEISHU_CHAT_ID", raising=False)
    state = {"requests": [], "ssh_calls": 0, "api_code": 0, "api_msg": "success", "posted_text": ""}

    def fake_urlopen(request, timeout=None):
        url = request.get_full_url()
        body = json.loads(request.data.decode()) if request.data else None
        state["requests"].append({"url": url, "method": request.get_method(), "body": body,
                                  "auth": request.get_header("Authorization")})
        if "tenant_access_token" in url:
            payload = {"code": 0, "tenant_access_token": "t-ok", "expire": 7200}
        elif "/im/v1/messages" in url and request.get_method() == "POST":
            state["posted_text"] = json.loads(body["content"])["text"]
            payload = {"code": state["api_code"], "msg": state["api_msg"],
                       "data": {"message_id": "om_fake_1", "create_time": "1700000000000"}}
        elif "/im/v1/messages" in url:
            payload = {"code": 0, "msg": "success", "data": {"items": [
                {"message_id": "om_fake_1", "create_time": "1700000000000",
                 "sender": {"sender_type": "app"}, "body": {"content": json.dumps({"text": state["posted_text"]})}}]}}
        else:
            payload = {"code": 0, "msg": "success", "data": {}}
        return io.BytesIO(json.dumps(payload).encode())

    def fake_run(cmd, **kwargs):
        state["ssh_calls"] += 1
        state["cmd"] = cmd
        for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
            monkeypatch.setenv(key, re.search(key + r"='([^']*)'", cmd[-1]).group(1))
        out = io.StringIO()
        with monkeypatch.context() as patcher:
            patcher.setattr(sys, "stdin", io.StringIO(kwargs["input"]))
            patcher.setattr(urllib.request, "urlopen", fake_urlopen)
            with contextlib.redirect_stdout(out):
                exec(module._REMOTE, {"__name__": "remote"})
        return SimpleNamespace(returncode=0, stdout=out.getvalue(), stderr="")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    module._state = state
    return module


def _posted(state):
    """最后一次发消息请求(一个用例里可能连发两次,要看的是最近这次)。"""
    return [r for r in state["requests"] if r["method"] == "POST" and "/im/v1/messages" in r["url"]][-1]


def test_send_text_posts_to_the_default_chat(fake_cloud, tmp_path, capsys):
    body = tmp_path / "msg.txt"
    body.write_text("外部待办 2 件\n最久 30 小时\n", encoding="utf-8")
    assert fake_cloud.main(["send-text", "--file", str(body)]) == 0
    request = _posted(fake_cloud._state)
    assert request["url"].endswith("/im/v1/messages?receive_id_type=chat_id")
    assert request["body"] == {"receive_id": DEFAULT_CHAT, "msg_type": "text",
                               "content": '{"text": "外部待办 2 件\\n最久 30 小时"}'}
    assert request["auth"] == "Bearer t-ok"
    result = json.loads(capsys.readouterr().out)
    assert result["code"] == 0 and result["message_id"] == "om_fake_1"


def test_dry_run_sends_nothing(fake_cloud, tmp_path, capsys):
    body = tmp_path / "msg.txt"
    body.write_text("只预览", encoding="utf-8")
    assert fake_cloud.main(["send-text", "--file", str(body), "--dry-run"]) == 0
    assert fake_cloud._state["ssh_calls"] == 0 and fake_cloud._state["requests"] == []
    out = capsys.readouterr().out
    assert "只预览" in out and DEFAULT_CHAT in out


def test_api_failure_is_reported_as_failure(fake_cloud, tmp_path, capsys):
    fake_cloud._state.update(api_code=230001, api_msg="Bot ability is not activated")
    body = tmp_path / "msg.txt"
    body.write_text("hello", encoding="utf-8")
    assert fake_cloud.main(["send-text", "--file", str(body)]) == 1
    out = capsys.readouterr().out
    assert "230001" in out and "Bot ability is not activated" in out


def test_explicit_chat_and_environment_override(fake_cloud, tmp_path, monkeypatch):
    body = tmp_path / "msg.txt"
    body.write_text("hello", encoding="utf-8")
    fake_cloud.main(["send-text", "--file", str(body), "--to", "oc_explicit"])
    assert _posted(fake_cloud._state)["body"]["receive_id"] == "oc_explicit"
    monkeypatch.setenv("COMPASS_FEISHU_CHAT_ID", "oc_from_env")
    fake_cloud.send_text("hi")
    assert _posted(fake_cloud._state)["body"]["receive_id"] == "oc_from_env"


def test_empty_text_is_refused_before_any_network(fake_cloud, tmp_path):
    body = tmp_path / "msg.txt"
    body.write_text("  \n", encoding="utf-8")
    with pytest.raises(SystemExit):
        fake_cloud.main(["send-text", "--file", str(body)])
    assert fake_cloud._state["ssh_calls"] == 0


def test_secret_never_reaches_stdout_or_stderr(fake_cloud, tmp_path, capsys):
    body = tmp_path / "msg.txt"
    body.write_text("hello", encoding="utf-8")
    fake_cloud.main(["send-text", "--file", str(body)])
    captured = capsys.readouterr()
    assert SECRET not in captured.out and SECRET not in captured.err


def test_recent_reads_back_the_last_messages(fake_cloud, tmp_path, capsys):
    body = tmp_path / "msg.txt"
    body.write_text("读回验证", encoding="utf-8")
    fake_cloud.main(["send-text", "--file", str(body)])
    capsys.readouterr()
    assert fake_cloud.main(["recent", "--limit", "2"]) == 0
    request = fake_cloud._state["requests"][-1]
    assert request["method"] == "GET"
    assert "/im/v1/messages?container_id_type=chat&container_id=" + DEFAULT_CHAT in request["url"]
    # 排序必须显式:实测不写时接口返回的是会话里最早的几条,读不到刚发出的消息
    assert "&page_size=2" in request["url"] and request["url"].endswith("&sort_type=ByCreateTimeDesc")
    items = json.loads(capsys.readouterr().out)["items"]
    assert items[0]["message_id"] == "om_fake_1" and items[0]["text"] == "读回验证"


def test_file_is_still_small_enough_to_read_in_one_sitting():
    assert (ROOT / "ops" / "feishu_read_via_cloud.py").read_text(encoding="utf-8").count("\n") < 240
