"""compass · 经 cloud 白名单 IP 中转读飞书多维表格(治家宽 IP 被 app 白名单拒 code 99991401)。

背景(2026-07-07 收敛执法 grounded):飞书 app 开了 IP 白名单,compass 家宽 IP 直读 →
`HTTP 400 code=99991401 "ip <IP> is denied by app setting"`(token 照拿到 · base token 没错)。
cloud egress IP(43.160.239.61)在白名单。本模块把"ssh cloud 跑远端 urllib"这条已验证路径
封装成可复用 helper,未来 compass 读飞书透明走 cloud,不再重新发现 IP 白名单坑(anchor #5/#6)。

凭据:本机金库 `~/.claude/.cache/.fde_api_secrets.env` 的 FEISHU_APP_ID/SECRET,经 ssh 远端 env
传入(不落 cloud 盘 · 不进本进程 argv 以外)。远端只跑 stdlib urllib,无需 cloud 装任何东西。

用法:
    python ops/feishu_read_via_cloud.py list-tables
    python ops/feishu_read_via_cloud.py count <table_id>
    python ops/feishu_read_via_cloud.py rows <table_id> [--limit N]
    python ops/feishu_read_via_cloud.py send-text --file <正文文件> [--to <会话 id>] [--dry-run]
    python ops/feishu_read_via_cloud.py recent [--limit N]          # 读回最近几条,用来验证发送
    # 库用:from ops.feishu_read_via_cloud import list_tables, table_row_count, send_text, recent_messages

2026-11-30 增加发消息:外部对接待办推送到用户的飞书点对点会话(同一条已验证的 cloud 中继通路)。
正文一律从文件读,不走命令行参数,避免中文与引号在 shell 里被改写。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

VAULT = Path(os.path.expanduser("~/.claude/.cache/.fde_api_secrets.env"))
SSH_HOST = os.environ.get("COMPASS_CLOUD_SSH", "cloud")
# FDE 管理 base(RGDK · v06 培训链)· 与 feishu_admin.py FDE_RGDK_BASE 一致
DEFAULT_BASE = os.environ.get("FDE_RGDK_BASE", "RGDKbrtZ1aMcEOsZ2GcczeFknNg")
# 用户的点对点会话(应用 cli_aaa8e75d34b89cb6);换会话用环境变量 COMPASS_FEISHU_CHAT_ID 或 --to,不改代码。
DEFAULT_CHAT_ID = "oc_c9fbb71be60e8d64fb0c854078b05847"


def _default_chat_id() -> str:
    return os.environ.get("COMPASS_FEISHU_CHAT_ID") or DEFAULT_CHAT_ID

# 远端 payload:读金库无法(creds 走 env),纯 stdlib。stdin 收 {op,base,table_id,limit,receive_id,text}。
_REMOTE = r'''
import os, sys, json, urllib.request, urllib.error
API="https://open.feishu.cn/open-apis"
req=json.loads(sys.stdin.read())
def http(url,data=None,token=None):
    h={"Content-Type":"application/json"}
    if token: h["Authorization"]="Bearer "+token
    r=urllib.request.Request(url,data=json.dumps(data).encode() if data is not None else None,
                             headers=h,method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(r,timeout=25) as resp: return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e: return json.loads(e.read().decode())
tok=http(API+"/auth/v3/tenant_access_token/internal",
         {"app_id":os.environ["FEISHU_APP_ID"],"app_secret":os.environ["FEISHU_APP_SECRET"]}).get("tenant_access_token")
base=req["base"]; op=req["op"]
if op=="list-tables":
    b=http(f"{API}/bitable/v1/apps/{base}/tables?page_size=100",token=tok)
    print(json.dumps({"code":b.get("code"),"msg":b.get("msg"),
                      "items":[{"table_id":t["table_id"],"name":t["name"]} for t in b.get("data",{}).get("items",[])]}))
elif op=="count":
    r=http(f"{API}/bitable/v1/apps/{base}/tables/{req['table_id']}/records?page_size=1",token=tok)
    print(json.dumps({"code":r.get("code"),"msg":r.get("msg"),"total":r.get("data",{}).get("total")}))
elif op=="rows":
    r=http(f"{API}/bitable/v1/apps/{base}/tables/{req['table_id']}/records?page_size={req.get('limit',10)}",token=tok)
    d=r.get("data",{})
    print(json.dumps({"code":r.get("code"),"msg":r.get("msg"),"total":d.get("total"),
                      "records":[it.get("fields",{}) for it in d.get("items",[])]},ensure_ascii=False,default=str))
elif op=="send-text":
    r=http(f"{API}/im/v1/messages?receive_id_type={req.get('receive_id_type','chat_id')}",
           {"receive_id":req["receive_id"],"msg_type":"text",
            "content":json.dumps({"text":req["text"]},ensure_ascii=False)},token=tok)
    print(json.dumps({"code":r.get("code"),"msg":r.get("msg"),
                      "message_id":(r.get("data") or {}).get("message_id")},ensure_ascii=False))
elif op=="recent":
    # 排序必须显式写:实测不写时接口返回的是会话里最早的几条,读不到刚发出的消息。
    r=http(f"{API}/im/v1/messages?container_id_type=chat&container_id={req['receive_id']}"
           f"&page_size={req.get('limit',3)}&sort_type=ByCreateTimeDesc",token=tok)
    items=[]
    for it in (r.get("data") or {}).get("items") or []:
        try: text=json.loads((it.get("body") or {}).get("content") or "{}").get("text","")
        except Exception: text=""
        items.append({"message_id":it.get("message_id"),"create_time":it.get("create_time"),
                      "sender_type":(it.get("sender") or {}).get("sender_type"),"text":text[:120]})
    print(json.dumps({"code":r.get("code"),"msg":r.get("msg"),"items":items},ensure_ascii=False))
'''


def _load_creds() -> dict:
    """从本机金库读 FEISHU_APP_ID/SECRET(strip 防 CRLF · 见 feishu_client CRLF 教训)。"""
    creds = {}
    if not VAULT.exists():
        sys.exit(f"[err] 金库不存在: {VAULT}")
    for line in VAULT.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        if k.strip() in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
            creds[k.strip()] = v.strip()
    if "FEISHU_APP_ID" not in creds or "FEISHU_APP_SECRET" not in creds:
        sys.exit("[err] 金库缺 FEISHU_APP_ID/SECRET")
    return creds


def _run(op: str, base: str | None = None, table_id: str | None = None,
         limit: int = 10, receive_id: str | None = None, text: str | None = None) -> dict:
    """经 cloud 跑一次远端读。creds 经 ssh 远端 env 传(不落盘)。"""
    creds = _load_creds()
    base = base or DEFAULT_BASE
    payload = json.dumps({"op": op, "base": base, "table_id": table_id, "limit": limit,
                          "receive_id": receive_id, "text": text})
    # 远端命令:env 赋值 + python3 从 stdin 收 payload。凭据在远端 shell 一次性 env,不写文件。
    remote_cmd = (
        f"FEISHU_APP_ID='{creds['FEISHU_APP_ID']}' "
        f"FEISHU_APP_SECRET='{creds['FEISHU_APP_SECRET']}' "
        f"python3 -c \"import sys,os;exec(sys.argv[1])\" {_shq(_REMOTE)}"
    )
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=15", "-o", "BatchMode=yes", SSH_HOST, remote_cmd],
        input=payload, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=90)
    if proc.returncode != 0:
        sys.exit(f"[err] ssh/remote fail rc={proc.returncode}: {proc.stderr[:300]}")
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001
        sys.exit(f"[err] 远端输出非 JSON: {e} · raw={proc.stdout[:300]}")


def _shq(s: str) -> str:
    """单引号包裹用于 ssh 远端 shell 的 python 源码参数。"""
    return "'" + s.replace("'", "'\"'\"'") + "'"


# ------------------------------------------------------------------ 库 API
def list_tables(base: str | None = None) -> dict:
    return _run("list-tables", base=base)


def table_row_count(table_id: str, base: str | None = None) -> int | None:
    return _run("count", base=base, table_id=table_id).get("total")


def read_records(table_id: str, limit: int = 10, base: str | None = None) -> dict:
    return _run("rows", base=base, table_id=table_id, limit=limit)


def send_text(text: str, receive_id: str | None = None) -> dict:
    """给一个会话发文本消息。返回 {"code", "msg", "message_id"};code 为 0 才算发出。"""
    return _run("send-text", receive_id=receive_id or _default_chat_id(), text=text)


def recent_messages(receive_id: str | None = None, limit: int = 3) -> dict:
    """读回一个会话里最近的几条消息,用来独立验证 send_text 的结果。"""
    return _run("recent", limit=limit, receive_id=receive_id or _default_chat_id())


def _read_text(file_arg: str | None) -> str:
    raw = sys.stdin.read() if file_arg in (None, "-") else Path(file_arg).read_text(encoding="utf-8")
    return raw.strip()


def main(argv=None) -> int:
    try:  # Windows 控制台默认 GBK · 飞书内容含 emoji/中文 → 强制 UTF-8 输出(errors=replace 兜底)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="经 cloud 白名单 IP 读写飞书(治 99991401)")
    ap.add_argument("op", choices=["list-tables", "count", "rows", "send-text", "recent"])
    ap.add_argument("table_id", nargs="?")
    ap.add_argument("--base", default=None)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--to", default=None, help="会话 id;默认是用户的点对点会话")
    ap.add_argument("--file", default=None, help="send-text 的正文文件;'-' 表示 stdin")
    ap.add_argument("--dry-run", action="store_true", help="只预览要发的内容,不发送")
    a = ap.parse_args(argv)
    if a.op in ("count", "rows") and not a.table_id:
        ap.error(f"{a.op} 需要 table_id")
    target = a.to or _default_chat_id()
    if a.op == "send-text":
        text = _read_text(a.file)
        if not text:
            sys.exit("[err] 正文为空,未发送")
        if a.dry_run:
            print(f"[dry-run] 会话 {target} · {len(text)} 字符,未发送:\n{text}")
            return 0
        res = _run("send-text", receive_id=target, text=text)
    elif a.op == "recent":
        res = _run("recent", limit=a.limit, receive_id=target)
    else:
        res = _run(a.op, base=a.base, table_id=a.table_id, limit=a.limit)
    print(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    return 0 if res.get("code") in (0, None) else 1


if __name__ == "__main__":
    sys.exit(main())
