#!/usr/bin/env python3
"""网关访问日志的体检(2026-12-24)。

[背景] 12/10–12/11 的事故里登录 598 次回 500。服务 active、端口通,导入报错有专门的行盯着,可"服务器出错"这件事
本身没有一行守着。这个脚本读 `journalctl -u compass -o short-iso` 的输出,数请求、5xx、登录结果、导入报错与堆栈。

用法(云机 ~/nautilus-compass 里):
  journalctl -u compass --since -26h --no-pager -o short-iso | python3 ops/gateway_journal_health.py
共两行输出。第一行固定以 `RESULT ok` / `RESULT FAIL` / `RESULT NO-DATA` 开头,登记表那一行按字面比"RESULT ok";
第二行是日志实际覆盖的时间窗。云机日志只留得到约 17 小时,所有数字只代表这个窗口。退出码 0=ok,1=其余。
只读。日志一条都没有也算不过:证明不了健康就不算健康。
"""
from __future__ import annotations

import re
import sys

ACCESS = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d):\d\d\S*\s+\S+\s+uvicorn\[\d+\]:\s+INFO:\s+\S+\s+-\s+'
                    r'"([A-Z]+) (\S+)[^"]*"\s+(\d{3})')
LOGIN_PATH = "/v1/auth/login"
REJECTED = {400, 401, 403, 422, 429}     # the client's problem (wrong password, bad request); not the server's


def summarize(stream) -> dict:
    """Counts over journalctl lines. first/last are the time of the first and last request seen."""
    counts = {"req": 0, "5xx": 0, "login_ok": 0, "login_rej": 0, "login_err": 0, "nomod": 0, "tb": 0, "first": "", "last": ""}
    for line in stream:
        hit = ACCESS.match(line)
        if hit:
            stamp, _method, path, status = hit.groups()
            status = int(status)
            counts["req"] += 1
            counts["first"] = counts["first"] or stamp
            counts["last"] = stamp
            if status >= 500:
                counts["5xx"] += 1
            if path.startswith(LOGIN_PATH):
                if 200 <= status < 300:
                    counts["login_ok"] += 1
                elif status in REJECTED:
                    counts["login_rej"] += 1
                else:
                    counts["login_err"] += 1
        elif "No module named" in line:
            counts["nomod"] += 1
        elif "Traceback (most recent call last)" in line:
            counts["tb"] += 1
    return counts


def report(stream) -> tuple[bool, list[str]]:
    """(过没过, 两行文字). 第一行给登记表按字面比,第二行说明数字覆盖的时间窗。"""
    s = summarize(stream)
    reasons = [name for name, key in (("5xx", "5xx"), ("login_err", "login_err"), ("nomod", "nomod"), ("tb", "tb")) if s[key]]
    head = (f"req={s['req']} 5xx={s['5xx']} login={s['login_ok']}/{s['login_rej']}/{s['login_err']}"
            f" nomod={s['nomod']} tb={s['tb']}")
    if not s["req"]:
        return False, [f"RESULT NO-DATA {head}", "window none"]
    if reasons:
        return False, [f"RESULT FAIL {head} reason={'+'.join(reasons)}", f"window {s['first']}..{s['last']}"]
    return True, [f"RESULT ok {head}", f"window {s['first']}..{s['last']}"]


def main() -> int:
    ok, lines = report(sys.stdin)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
