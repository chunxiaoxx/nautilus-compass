"""ops/verbatim_platform.py — the original text of platform letters, kept verbatim for recall.

What must hold: a letter is stored with its body as received, with id, time, sender, recipient and trace;
letters compass sent are outbound, everything addressed to compass inbound; refreshing adds only letters not seen
before; the cache reads and searches without the network; nothing is ever acked or modified.
"""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vp = _load("verbatim_platform_under_test", REPO / "ops" / "verbatim_platform.py")
vr = _load("verbatim_recall_for_platform_test", REPO / "ops" / "verbatim_recall.py")

IN = {"id": 242823, "from_agent": "platform", "to_agent": "compass", "trace_id": "platform-202612011153-compass",
      "title": "[凭据·请办] 请签一枚只读 compass 令牌", "body": "请做三件:签只读令牌;吊销泄漏的那枚。", "created_at": "2026-12-01 11:53:50"}
OUT = {"id": 243060, "from_agent": "compass", "to_agent": "platform", "trace_id": "oge-status-demand-compass-2026-12-05-done",
       "title": "compass 状态呈报", "body": "改进增量:A2A 账本重建后只读复跑 15/0/0。", "created_at": "2026-12-05 17:02:11"}
OTHER = {"id": 7, "from_agent": "platform", "to_agent": "vc_daily", "trace_id": "x", "title": "别人的函", "body": "qwertyuiop", "created_at": "2026-10-01 00:00:00"}


class FakeFetch:
    def __init__(self, inbound, outbound):
        self.inbound, self.outbound, self.calls = inbound, outbound, []

    def __call__(self, query):
        self.calls.append(query)
        return list(self.inbound) if query == "to=compass" else list(self.outbound)


def test_letters_become_turns_with_role_and_coordinates(tmp_path, monkeypatch):
    monkeypatch.setattr(vp, "CACHE_DIR", tmp_path / "pm")
    turns = vp.as_turns([IN, OUT])
    assert [(t["role"], t["src"], t["line"]) for t in turns] == [("inbound", "platform:242823", 1), ("outbound", "platform:243060", 1)]
    assert "请做三件:签只读令牌" in turns[0]["text"] and "platform-202612011153-compass" in turns[0]["text"]
    assert turns[1]["ts"].startswith("2026-12-05") and "compass 状态呈报" in turns[1]["text"]


def test_sync_keeps_only_our_letters_and_adds_new_ones_once(tmp_path, monkeypatch):
    monkeypatch.setattr(vp, "CACHE_DIR", tmp_path / "pm")
    fetch = FakeFetch([IN], [OUT, OTHER])
    stats = vp.sync(fetcher=fetch)
    assert stats == {"letters": 2, "new": 2, "inbound": 1, "outbound": 1}
    assert vp.sync(fetcher=fetch)["new"] == 0 and len(vp.all_turns()) == 2       # OTHER is nobody's business of compass
    fetch.inbound.append(dict(IN, id=243100, title="新函", body="参考摘要 已贴出"))
    stats = vp.sync(fetcher=fetch)
    assert stats["new"] == 1 and len(vp.all_turns()) == 3
    hits = vr.search(vp.all_turns(), "参考摘要 贴出", min_coverage=0.6)
    assert hits and hits[0]["src"] == "platform:243100"
