# Security advisory draft · 2026-11-30 (NOT PUBLISHED)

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
- **Patched**: 3.3.1 (pending release). The fix is on `main` since commit `17e89e78` (2026-11-23); no release has been cut since.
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

1. Cut the patch release (3.3.1) so the advisory has a patched version to point to.
2. Confirm the severity vector, and whether to request a CVE ID.
3. Approve the wording; then send this draft to the reporter for review before publishing, as promised.
