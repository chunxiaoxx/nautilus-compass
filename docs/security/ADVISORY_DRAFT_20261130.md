# Security advisory draft · 2026-11-30 (NOT PUBLISHED)

> [实测·2026-11-30 进展] 3.3.1 已发布到 PyPI,GitHub Release 已建。GitHub Security Advisory 草稿已建:**GHSA-5f3j-px8j-54xj**(未发布,High,GitHub 按 CVSS 向量算得 8.2;pip 包 `>= 1.0.1, <= 3.3.0` → 修复 3.3.1;弱点 CWE-862、CWE-290、CWE-22;已登记报告人 GitHub 账号 shaikn6 为 reporter)。草稿全文已于 2026-11-30 11:53 发给报告人审阅;约定的口径是 12/3 前无回音则按稿发布。是否申请 CVE 编号待维护者定。

> 状态:草稿。用途有两个:发给报告人 Nagizaaz Shaik 审阅(2026-11-28 回信里承诺的事),以及供维护者批准后录入 GitHub Security Advisory。
> 未经维护者批准,不得发布。中文说明放在每节末尾的引用行里。

## Package

`nautilus-compass` on PyPI · source: `chunxiaoxx/nautilus-compass`

## Title

Unauthenticated cross-project memory disclosure and path escape in the nautilus-compass v14 HTTP API

## Severity (proposed — maintainer to confirm)

High · CVSS 3.1 `AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:L/A:N` = 8.1

> [推断] 评分是我的建议值,不是工具计算后经维护者确认的结论。是否申请 CVE 编号也待定;建议申请。

## Affected versions

- **Affected**: `>= 1.0.1, <= 3.3.0` on PyPI. The two routes were added in v1.0.1 (commit `65b5f219`, 2026-06-20) and ship in every release checked: tags v3.0.0, v3.0.1, v3.1.0, v3.1.2, v3.2.0, v3.3.0.
- **Patched**: 3.3.1 (released 2026-11-30). The fix is on `main` since commit `17e89e78` (2026-11-23); 3.3.1 is v3.3.0 plus only this fix.
- **Scope**: only self-hosted instances of `compass_http_v09.py` that expose `/v1/v14/*` to a network. The hosted service at `compass.nautilus.social` was fixed on 2026-11-23: the server binds to loopback only and the public domain returns 404 for `/v1/*`.

> [实测] 版本范围是逐个标签比对处理函数签名得出的;公网 404 与回环监听是 2026-11-28 从外网和服务器两侧实测的。
> [实测] 2.x 时期的各个发布版没有逐个核对,只核对了引入提交与 3.x 各标签。

## Description

Two routes of the optional HTTP server trusted the caller for identity and accepted an unconstrained project name:

- `GET /v1/v14/recall` — with `scope=user` it returned memories across projects without authentication; a caller-supplied `X-Tenant-ID` header was accepted by the handler.
- `POST /v1/v14/ingest_obs` — accepted a `project` value containing path-traversal sequences, so a request could place a memory file outside the intended project directory.

## Impact

An unauthenticated network client could read memory entries belonging to other projects, and write memory files outside the intended project directory. Memory entries can hold session notes and operational detail, so the confidentiality impact is high.

## Patches

Commit `17e89e78` (2026-11-23):

- both routes require a Bearer JWT; identity is derived only from the verified token, and the legacy `X-User-ID` / `X-Tenant-ID` headers are ignored;
- the project is taken only from a server-side user→project mapping; mapping entries that contain `/`, `\`, `..` or a null byte are dropped.

## Workarounds (until a patched release is available)

- deploy from `main` at `17e89e78` or later; or
- keep `/v1/v14/*` behind an authenticating reverse proxy and bind the server to loopback.

## Post-fix verification against the deployed service (2026-11-28)

1. `GET /v1/v14/recall?q=test&scope=user` with no `Authorization` header and a spoofed `X-Tenant-ID` → **401**.
2. `POST /v1/v14/ingest_obs` with a valid token and project `../../../../tmp/x` → **403** (`project is not mapped to the authenticated user`); no file was created outside the memory root.

## References

- Public record: https://github.com/chunxiaoxx/nautilus-compass/issues/66
- `SECURITY.md` — Hall of Fame; `CHANGELOG.md` — *Security · 2026-11-23*

## Credits

Reported by **Nagizaaz Shaik** through private disclosure, who also reviewed the fix commit and specified the two deployment checks above.

## Open decisions for the maintainer

1. 发布安全公告:等报告人审阅(12/3 前无回音则按稿发布),发布时在 GitHub 上点 Publish。
2. CVE 编号:用户 2026-11-30 批准申请;已通过接口向 GitHub 提交申请(接口返回 202 已受理),编号待分配,发布前回读确认。
3. 以下各项已在 2026-11-30 完成,留作记录:补丁版本 3.3.1 已发;3.3.2(修 pip 安装后 compass-mcp 启动即崩)已发,公告里的修复版本仍是 3.3.1——安全修复自 3.3.1 起生效,3.3.2 只修打包;草稿全文已发报告人审阅。
