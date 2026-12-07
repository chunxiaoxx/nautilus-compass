#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审计席例行体检(2026-11-22 用户拍板"审计常态化")——只读探针,跨 Mac/cloud/GitHub。

背景:11/17-11/22 一次人工审计抓出五台"坏了没人知道"的仪器(loop 断供 3 天/判官假红
10 天/记忆服务无效数周/治理欠账 18 天/CI 盲区第 4 次)——审计不该靠人想起来。

纪律:
  · 只读:不发函、不 ack、不写 memory、不开轮、不改远端任何文件(10/24 单写定谳兼容)。
  · 每探针独立 try/except,单点失败记 UNREACHABLE 不拖垮整轮;永不抛异常退出。
  · 产出:runtime/audit/seat_rounds/<ts>.md 报告 + seat_log.md 一行汇总;RED 弹 Windows 气泡;
    报告 git commit(不 push)。
  · 调度:Windows 计划任务 compass-audit-seat 每日 09:30(ops/audit_seat_round.ps1 包装)。

判定口径(红=需人马上看;黄=知悉;绿=正常):
  loop 轮龄>3h 红 / CHANNEL_DOWN 标记 红 / 判官全同色 红
  API Error 尾部>0 黄 / 仓 ahead>0 黄 / 治理 M1 未落写 黄 / soul 连败≥3 或熔断 黄
  判官轮龄>4h 黄 / 信箱未读>0 黄 / 草稿 PR≥15 黄 / 机器不可达 黄
  常驻服务登记表(ops/service_registry.json)每行每天验一次:red 行失败红、amber/info 行失败黄、够不着 UNREACH
"""
from __future__ import annotations

import base64
import json
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT_DIR = ROOT / "runtime" / "audit"
ROUNDS = AUDIT_DIR / "seat_rounds"
LOG = AUDIT_DIR / "seat_log.md"
KEY = Path.home() / ".ssh" / "id_ed25519"
MAC = "chunxiao.wang@192.168.5.120"
SSH = ["ssh", "-i", str(KEY), "-o", "ConnectTimeout=10", "-o", "BatchMode=yes"]
CLOUD_SSH = ["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", "cloud"]
REGISTRY = ROOT / "ops" / "service_registry.json"


def _b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


def mac(script: str, timeout: int = 90) -> str:
    r = subprocess.run(SSH + [MAC, f"echo {_b64(script)} | base64 -d | bash"],
                       capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "") + (("\n[err]" + r.stderr[-200:]) if r.returncode else "")


def cloud(script: str, timeout: int = 120) -> str:
    """2026-12-06 起直连云机(此前经 Mac 跳转,Mac 一关机云端探针全部够不着)。"""
    r = subprocess.run(CLOUD_SSH + [f"echo {_b64(script)} | base64 -d | bash"],
                       capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    return (r.stdout or "") + (("\n[err]" + r.stderr[-200:]) if r.returncode else "")


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str]] = []  # (probe, level, reading, note)

    def add(self, name: str, level: str, reading: str, note: str = "") -> None:
        self.rows.append((name, level, reading, note))
        print(f"[{level:5}] {name}: {reading} {note}")

    def worst(self) -> str:
        for lv in ("RED", "AMBER", "UNREACH", "GREEN"):
            if any(r[1] == lv for r in self.rows):
                return lv
        return "GREEN"


def probe_loop(rep: Report) -> None:
    name = "Mac 值守 loop"
    try:
        out = mac(
            "cd ~/Projects/nautilus-compass && python3 -c \"import json,datetime as d;"
            "s=json.load(open('runtime/loop/state.json'));"
            "t=d.datetime.strptime(s['last_round_ts'],'%Y-%m-%d %H:%M')-d.timedelta(hours=8);"
            "print(s['round'], round((d.datetime.utcnow()-t).total_seconds()/3600,1))\"; "
            "grep -c 'API Error' <(tail -40 runtime/loop/rounds.log); ls runtime/loop/CHANNEL_DOWN 2>/dev/null | wc -l")
        lines = [l.strip() for l in out.splitlines() if l.strip() and not l.startswith("[err]")]
        rnd, age = lines[0].split()
        api_err, down = int(lines[1]), int(lines[2])
        age_f = float(age)
        if age_f < -0.5:  # 时间戳口径漂移(state.json 为北京时间)——不能静默判绿
            level, note = "AMBER", "轮龄为负=时间戳口径异常"
        elif age_f > 3 or down:
            level, note = "RED", ""
        else:
            level, note = ("AMBER" if (age_f > 2.5 or api_err) else "GREEN"), ""
        rep.add(name, level, f"R{rnd} 轮龄{age}h", f"{note} 近轮API Error={api_err} CHANNEL_DOWN={down}".strip())
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_canary(rep: Report) -> None:
    name = "通道金丝雀"
    try:
        out = mac("cat ~/Projects/nautilus-compass/runtime/loop/channel_canary_state.json 2>/dev/null; "
                  "echo; tail -1 ~/Projects/nautilus-compass/runtime/loop/canary.log 2>/dev/null")
        lines = [l for l in out.splitlines() if l.strip()]
        st = json.loads(lines[0])
        ok_age = round((time.time() - float(st.get("last_ok") or 0)) / 3600, 1)
        level = "RED" if int(st.get("streak") or 0) >= 2 else ("AMBER" if int(st.get("streak") or 0) >= 1 or ok_age > 1.5 else "GREEN")
        rep.add(name, level, f"streak={st.get('streak')} 上次OK={ok_age}h前")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_repo(rep: Report) -> None:
    name = "仓 CI 盲区(ahead)"
    try:
        out = mac("cd ~/Projects/nautilus-compass && git fetch -q origin 2>/dev/null; git rev-list --count origin/main..HEAD; "
                  "git status --porcelain | wc -l")
        ahead, dirty = [int(x) for x in out.split()[:2]]
        rep.add(name, "AMBER" if ahead else "GREEN", f"ahead={ahead}", f"dirty={dirty}")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_governance(rep: Report) -> None:
    name = "治理欠账 M1-M3"
    try:
        out = mac("grep -c '终态坐标' ~/infra/baseline/INFRA_BASELINE.md 2>/dev/null; grep -c '终态坐标' ~/.claude/ORG_BRIEF.md 2>/dev/null")
        a, b = [int(x) for x in out.split()[:2]]
        rep.add(name, "GREEN" if (a and b) else "AMBER", f"INFRA_BASELINE命中={a} ORG_BRIEF命中={b}",
                "" if (a and b) else "COORD_1104 开出至今未落写")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_soul(rep: Report) -> None:
    name = "soul 自改(cloud)"
    try:
        out = cloud("cat ~/nautilus-soul-workspace/.soul-failure-state.json; echo; ls ~/nautilus-soul-workspace/.soul-pause 2>/dev/null | wc -l")
        lines = [l for l in out.splitlines() if l.strip()]
        st = json.loads(lines[0])
        paused = int(lines[1])
        c = int(st.get("consecutive") or 0)
        level = "AMBER" if (paused or c >= 3) else "GREEN"
        rep.add(name, level, f"连败={c}/5 pause={paused}")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_judge(rep: Report) -> None:
    name = "PR 机审器(cloud)"
    try:
        out = cloud("journalctl -u nautilus-pr-review --since '6 hours ago' --no-pager 2>/dev/null | grep -a 'pr_review {' | tail -1")
        m = re.search(r"\{.*\} at (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", out)
        if not m:
            rep.add(name, "AMBER", "6h 无运行记录")
            return
        summ = eval(m.group(0)[: m.group(0).rfind("} at") + 1])  # noqa: S307 - journal 自家格式
        # journal 时间戳=cloud 本地时(UTC+8),本机亦 UTC+8,按本地时解析即对;勿再减 timezone
        ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        age = round((time.time() - ts) / 3600, 1)
        level = "RED" if summ.get("monotone_alert") else ("AMBER" if age > 4 else "GREEN")
        rep.add(name, level, f"审{summ.get('reviewed')} 绿{summ.get('green')} 红{summ.get('red')} 灰{summ.get('grey')} 轮龄{age}h",
                "全同色警报!" if summ.get("monotone_alert") else "")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_mailbox(rep: Report) -> None:
    name = "平台信箱未读"
    try:
        out = mac("cd ~/Projects/nautilus-compass && .venv/bin/python scripts/platform_mail.py check --to compass 2>/dev/null | tail -1")
        m, where = re.search(r"total:\s*(\d+)", out), "Mac"
        if not m:                      # 信箱在平台上,Mac 关机它没停:本机读得到就读本机的
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "platform_mail.py"), "check", "--to", "compass"],
                               capture_output=True, text=True, timeout=60, cwd=ROOT, encoding="utf-8", errors="replace")
            out = (r.stdout or "")[-200:]
            m, where = re.search(r"total:\s*(\d+)", out), "本机"
        if not m:
            rep.add(name, "UNREACH", "读不到未读数", (out.strip().replace("\n", " ") or "Mac 与本机都没有回数")[-60:])
            return
        n = int(m.group(1))
        rep.add(name, "AMBER" if n != 0 else "GREEN", f"unread={n}(经{where})")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


def probe_github(rep: Report) -> None:
    name = "GitHub 草稿 PR 积压"
    try:
        cred = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n",
                              capture_output=True, text=True, timeout=30, cwd=ROOT).stdout
        tok = dict(l.split("=", 1) for l in cred.splitlines() if "=" in l).get("password", "")
        req = urllib.request.Request("https://api.github.com/repos/chunxiaoxx/nautilus-core/pulls?state=open&per_page=100",
                                     headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            prs = json.load(r)
        drafts = [p for p in prs if p.get("draft")]
        rep.add(name, "AMBER" if len(drafts) >= 15 else "GREEN", f"开放={len(prs)} 草稿={len(drafts)}")
    except Exception as e:  # noqa: BLE001
        rep.add(name, "UNREACH", "-", str(e)[:80])


# ---- 常驻服务登记表(2026-12-06)· 每一行:什么东西、怎么证明它活着、谁负责;每天逐行验 ----

def _task_state(task: str) -> tuple[int | None, int | None]:
    """(上次运行距今多少分钟, 上次结果)。读不出来返回 (None, None)。"""
    r = subprocess.run(["schtasks", "/Query", "/TN", task, "/V", "/FO", "LIST"], capture_output=True, text=True,
                       timeout=30, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return None, None
    out = r.stdout or ""
    run = re.search(r"Last Run Time:\s*(.+)", out) or re.search(r"上次运行时间:\s*(.+)", out)
    result = re.search(r"Last Result:\s*(-?\d+)", out) or re.search(r"上次结果:\s*(-?\d+)", out)
    age = None
    if run:
        for fmt in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                age = int((time.time() - time.mktime(time.strptime(run.group(1).strip(), fmt))) // 60)
                break
            except ValueError:
                continue
    return age, (int(result.group(1)) if result else None)


def _http_status(method: str, url: str, timeout_s: int) -> int | None:
    req = urllib.request.Request(url, data=b"{}", method=method,
                                headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:  # noqa: BLE001
        return None


def _run_cloud(command: str, timeout: int = 60) -> tuple[int, str]:
    """(退出码, 输出)。连接失败或卡住时再试一次:笔记本网络抖一下,不能读成"云机死了"。"""
    for attempt in (1, 2):
        try:
            r = subprocess.run(CLOUD_SSH + [command], capture_output=True, text=True, timeout=timeout,
                               encoding="utf-8", errors="replace")
            out = r.stdout or ""
            if r.returncode == 0 or out.strip() or attempt == 2:
                return r.returncode, out
        except subprocess.TimeoutExpired:
            if attempt == 2:
                return 124, ""
    return 124, ""


def _run_local(argv: list[str], timeout_s: int) -> tuple[int, str]:
    r = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=timeout_s,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "")[-160:]


def _sha(path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).expanduser().read_bytes()).hexdigest()


def _tcp(host: str, port: int, timeout_s: float) -> bool:
    """TCP 能建连才算在线。ping 不算:Mac 关机时同一个地址可能有别的设备应答。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout_s)
            s.connect((host, int(port)))
    except OSError:
        return False
    return True


def run_check(check: dict) -> tuple[bool | None, str]:
    """One proof. (True/False, reading) or (None, reading) when the machine could not be reached at all."""
    kind = check["type"]
    if kind == "windows_task":
        age, result = _task_state(check["task"])
        if age is None:
            return None, "任务不存在或读不出上次运行时间"
        # 267009(0x41301)= 任务正在运行。本席查自己那一行时,计划程序报的就是它——12/7 09:31 那一跑
        # 因为"自己正在跑"把自己判成了红。正在运行算活着;别的非零结果照旧算失败。
        running = result == 267009
        ok = (result == 0 or running) and age <= check.get("max_age_min", 120)
        return ok, f"上次运行 {age} 分钟前,结果 {result}" + ("(正在运行)" if running else "")
    if kind == "http":
        status = _http_status(check.get("method", "POST"), check["url"], int(check.get("timeout_s", 20)))
        if status is None:
            return False, f"{check.get('timeout_s', 20)} 秒内没有应答"       # the thing itself is down, not the network
        return status == check["expect"], f"HTTP {status}(应为 {check['expect']})"
    if kind == "ssh_cloud":
        rc, out = _run_cloud(check["command"])
        if rc != 0 and not out.strip():
            return None, "云机连不上"
        return check["expect"] in out, (out.strip().replace("\n", " ") or f"退出码 {rc}")[:60]
    if kind == "local_cmd":
        rc, out = _run_local(check["argv"], int(check.get("timeout_s", 120)))
        return rc == 0, (out.strip().replace("\n", " ") or f"退出码 {rc}")[:60]
    if kind == "files_equal":
        a, b = _sha(check["a"]), _sha(check["b"])
        return a == b, "内容一致" if a == b else "两边内容不同"
    if kind == "tcp":
        open_ = _tcp(check["host"], int(check["port"]), float(check.get("timeout_s", 5)))
        return open_, f"{check['host']}:{check['port']} " + ("能建连" if open_ else "连不上")
    return None, f"不认识的检查类型 {kind!r}"


def probe_registry(rep: "Report", path=None) -> None:
    try:
        rows = json.loads(Path(path or REGISTRY).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        rep.add("常驻服务登记表", "RED", "登记表读不出来", str(e)[:80])
        return
    for row in rows:
        name = f"登记表·{row.get('name', '?')}"
        try:
            ok, reading = run_check(row["check"])
        except Exception as e:  # noqa: BLE001
            rep.add(name, "UNREACH", str(e)[:60], row.get("alive", ""))
            continue
        if ok is None:
            rep.add(name, "UNREACH", reading, row.get("alive", ""))
        elif ok:
            rep.add(name, "GREEN", reading)
        else:
            rep.add(name, {"red": "RED", "amber": "AMBER", "info": "AMBER"}.get(row.get("level", "red"), "RED"), reading, row.get("alive", ""))


def notify(level: str, summary: str) -> None:
    if level != "RED":
        return
    ps = ("Add-Type -AssemblyName System.Windows.Forms;"
          "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Warning;"
          "$n.Visible=$true;$n.ShowBalloonTip(15000,'compass 审计席 RED',\"" + summary.replace('"', "'") + "\",[System.Windows.Forms.ToolTipIcon]::Warning);Start-Sleep 12;$n.Dispose()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Drawing;" + ps],
                       capture_output=True, timeout=40)
    except Exception:  # noqa: BLE001
        pass


A2A_EVIDENCE_DIR = ROOT / "docs" / "evidence" / "a2a_pilot"
A2A_REMOTE_DIR = "/home/ubuntu/compass-evidence/a2a_pilot"
A2A_PILOT_START, A2A_PILOT_END = "2026-12-07", "2026-12-20"  # 对 google-agentic-commerce/a2a-x402#198 承诺的试点窗口
A2A_RECEIPT_START = "2026-12-14"  # 第二周起每次运行带 ed25519 签名回执(对方 2026-11-30 确认)
A2A_PUBLIC_KEY = A2A_EVIDENCE_DIR / "keys" / "a2a_pilot_ed25519_public.json"
A2A_BUNDLE = re.compile(r"^a2a_readonly_(\d{4}-\d{2}-\d{2})\.json$")


def _a2a_receipt_tool():
    """ops/a2a_receipt.py, loaded by path (ops/ is not a package)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("a2a_receipt", ROOT / "ops" / "a2a_receipt.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_a2a_evidence(evidence_dir, trusted_key, receipt_from: str = A2A_RECEIPT_START) -> tuple[int, int, list[str]]:
    """逐个核对证据包与它的签名回执。只读。返回 (证据包数, 验签通过数, 问题列表)。

    证据包指文件名带日期的 a2a_readonly_YYYY-MM-DD.json。回执从 receipt_from 当天起必须有;更早的(第一周)不需要。
    """
    evidence_dir = Path(evidence_dir)
    verifier = _a2a_receipt_tool()
    problems, verified = [], 0
    bundles = sorted(p for p in evidence_dir.iterdir() if A2A_BUNDLE.match(p.name))
    expected_receipts = set()
    for bundle in bundles:
        day = A2A_BUNDLE.match(bundle.name).group(1)
        receipt = bundle.with_name(f"a2a_pilot_receipt_{day.replace('-', '')}.json")
        expected_receipts.add(receipt.name)
        if not receipt.exists():
            if day >= receipt_from:
                problems.append(f"{bundle.name} 缺回执")
            continue
        ok, reason = verifier.verify(receipt, bundle, trusted_key)
        if ok:
            verified += 1
        else:
            problems.append(f"{receipt.name} {reason}")
    for stray in sorted(p.name for p in evidence_dir.glob("a2a_pilot_receipt_*.json") if p.name not in expected_receipts):
        problems.append(f"{stray} 没有对应的证据包")
    return len(bundles), verified, problems


def collect_a2a_evidence(rep: "Report") -> None:
    """把云端每日只读核验产出的证据包与签名回执拉回仓库(只新增,不覆盖已有文件),逐个验签,并入本轮提交。

    云端 crontab 08:30 跑 /home/ubuntu/compass-ops/a2a_pilot_daily.sh(窗口 12/07–12/20),本席 09:30 拉。
    窗口内当天该有的证据包没拉到 → 黄;12/14 起有证据包缺回执或验签不过 → 红。任何失败只记一行,不影响体检。
    """
    A2A_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", "cloud",
                        f"ls {A2A_REMOTE_DIR}/*.json 2>/dev/null | xargs -n1 basename"],
                       capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    remote = [line.strip() for line in (r.stdout or "").splitlines() if line.strip().endswith(".json")]
    if r.returncode != 0 and not remote:
        rep.add("A2A 试点证据", "UNREACH", "云端清单取不到", (r.stderr or "")[-60:])
        return
    new = [name for name in remote if not (A2A_EVIDENCE_DIR / name).exists()]
    for name in new:
        subprocess.run(["scp", "-q", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes",
                        f"cloud:{A2A_REMOTE_DIR}/{name}", str(A2A_EVIDENCE_DIR / name)],
                       capture_output=True, timeout=120)
    pulled = [name for name in new if (A2A_EVIDENCE_DIR / name).exists()]
    today = time.strftime("%Y-%m-%d")
    if A2A_PILOT_START <= today <= A2A_PILOT_END and not (A2A_EVIDENCE_DIR / f"a2a_readonly_{today}.json").exists():
        rep.add("A2A 试点证据", "AMBER", f"今日证据未到(新增 {len(pulled)})", "云端 08:30 应已产出")
    else:
        rep.add("A2A 试点证据", "GREEN", f"云端 {len(remote)} 个,本次拉回 {len(pulled)} 个")
    if not A2A_PUBLIC_KEY.exists():
        rep.add("A2A 回执", "AMBER", "公钥未入库", f"{A2A_RECEIPT_START} 前要有 docs/evidence/a2a_pilot/keys/{A2A_PUBLIC_KEY.name}")
        return
    total, verified, problems = check_a2a_evidence(A2A_EVIDENCE_DIR, A2A_PUBLIC_KEY)
    rep.add("A2A 回执", "RED" if problems else "GREEN", f"{verified}/{total} 份验签通过", problems[0] if problems else "")


def main() -> int:
    ROUNDS.mkdir(parents=True, exist_ok=True)
    rep = Report()
    for p in (probe_loop, probe_canary, probe_repo, probe_governance, probe_soul, probe_judge, probe_mailbox, probe_github,
              collect_a2a_evidence, probe_registry):
        try:
            p(rep)
        except Exception as e:  # noqa: BLE001
            rep.add(p.__name__, "UNREACH", "-", str(e)[:80])
    worst = rep.worst()
    ts = time.strftime("%Y%m%d-%H%M%S")  # 秒级:同分钟多跑不互相覆盖
    lines = [f"# 审计席例行体检 · {ts} · 总判 {worst}", "",
             "| 探针 | 判 | 读数 | 备注 |", "|---|---|---|---|"]
    lines += [f"| {n} | {lv} | {rd} | {note} |" for n, lv, rd, note in rep.rows]
    lines += ["", f"[实测] 全部读数为本席只读探针当场取得;UNREACHABLE=机器不在网段/超时,非故障。",
              "", "判级口径见 ops/audit_seat_round.py 文件头。"]
    (ROUNDS / f"{ts}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"- {ts} · **{worst}** · " + "; ".join(f"{n}={lv}" for n, lv, _, _ in rep.rows) + "\n")
    reds = [f"{n}:{rd}" for n, lv, rd, _ in rep.rows if lv == "RED"]
    if reds:
        notify(worst, " | ".join(reds)[:200])
    try:
        staged = subprocess.run(["git", "add", "runtime/audit", "docs/evidence/a2a_pilot"], cwd=ROOT, capture_output=True, timeout=30)
        if staged.returncode == 0:
            subprocess.run(["git", "commit", "-q", "-m", f"chore(audit): 审计席例行体检 {ts} 总判{worst}"],
                           cwd=ROOT, capture_output=True, timeout=30)
    except Exception:  # noqa: BLE001
        pass
    print(f"\n总判: {worst} · 报告: runtime/audit/seat_rounds/{ts}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
