# 安全公告 GHSA-5f3j-px8j-54xj:发布记录与勘误(2026-11-30)

> [实测·2026-11-30 21:35] 公告**已发布**:https://github.com/chunxiaoxx/nautilus-compass/security/advisories/GHSA-5f3j-px8j-54xj 。High,CVSS 3.1 `AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:L/A:N` = 8.2;弱点 CWE-862、CWE-290、CWE-22;pip 包受影响范围 `>= 2.3.0, <= 3.3.0`,修复版本 3.3.1;报告人 Nagizaaz Shaik(GitHub 账号 shaikn6)登记为 reporter。发布依据:用户 11/30 批准发布;报告人 11/30 14:32 回信"公告稿与我的报告一致,可以发布",并要求发布后把链接发给他核对署名。匿名访问公告页实测 200,标题、范围、修复版本、三个 CWE 均与预期一致。
>
> 发布前回读时发现并更正了一处错误(见第二节)。CVE 编号已向 GitHub 申请,21:40 回读仍未分配;GitHub 文档写明编号在其审核后预留、公告公开后再发布 CVE 详情,通常 72 小时内。报告人的署名状态是"待接受":GitHub 只在本人接受后公开显示账号名,已在回信里请他接受。

## 一、发布前后做了什么

| 时间(北京时间) | 动作 | 读数 |
|---|---|---|
| 11/30 11:52 | 建草稿、登记报告人、申请 CVE | 接口返回已受理 |
| 11/30 11:53 | 草稿全文发报告人审阅 | — |
| 11/30 14:32 | 报告人回信同意发布 | 邮件线程 `1a1ab9487dc51507` |
| 11/30 21:26 | 发布前逐项回读:草稿正文与发给报告人的文本逐行比对;补丁版本在 PyPI;公网入口对旧请求返回 404;**逐个下载 PyPI 上的 22 个发布版,看包里有没有这两条路由** | 正文 23 行一致;发现范围起点写错 |
| 11/30 21:33 | 把受影响范围改成 `>= 2.3.0, <= 3.3.0` | 回读确认 |
| 11/30 21:35 | 发布 | 状态 `published`,匿名访问 200 |
| 11/30 21:40 | 回信报告人:链接、范围更正的来龙去脉、请他接受署名、CVE 待分配 | 线程 8 封 → 9 封,最后一封是我们发的 |

## 二、勘误:受影响范围的起点

草稿、CHANGELOG 和 v3.3.1 的发布说明起初都写"自 v1.0.1 起,v3.3.0 及之前的版本都带它"。**不成立。**

- [实测] PyPI 上的 22 个发布版里,1.0.0 至 2.2.0 这 13 个版本的包里没有这两条路由(`compass_http_v09.py` 是 1018 行、20 条路由);2.3.0 起才有(1668 行、24 条路由)。逐版本的表在 `docs/evidence/advisory_range_check_20261130/`。
- [实测] 分版本的暴露情况:2.3.0、3.0.0、3.0.1 两条路由都不要求令牌;3.1.1 至 3.3.0 的 `ingest_obs` 自 2026-08-30 起要求令牌,但项目名仍取自请求并直接拼进路径,`recall` 一直不要求令牌。
- 错在哪里:当时的依据只有引入提交 `65b5f219` 和 3.x 的几个标签,2.x 及更早的发布包没有逐个看,记录里也写了"2.x 时期的各个发布版没有逐个核对",却仍然对外写成了确定的范围。"1.0.1"是 HTTP 服务模块自己的版本号(`compass_http_v09.py` 开头的 `SERVER_VERSION`),被误当成了包版本;PyPI 上也没有 1.0.1 这个版本。
- 已更正的位置:公告(发布前改好)、主分支 `CHANGELOG.md` 的 3.3.1 条目、v3.3.1 的 GitHub Release 说明(各留一行勘误)。两个补丁分支与标签里的 CHANGELOG 文本没有改写,标签保持不动。
- 回信里的一个小错:给报告人的第一封回信把 2.3.0 之前的发布版数成了 12 个,实际 13 个,已另发一封更正。

教训:对外的版本范围只能由"下载发布产物逐版本检查"得出;只看标签和提交,看到的可能是另一份文件(本次仓库文件与服务器上的文件曾经分叉,6/20 才对齐)。同类检查脚本见 `docs/evidence/advisory_range_check_20261130/pypi_version_scan.py`,对应需求 R25。

## 三、公告正文(与已发布版本一致,Markdown 标记略)

### Impact

An unauthenticated network client could read memory entries belonging to other projects, and write memory files outside the intended project directory. Memory entries can hold session notes and operational detail, so the confidentiality impact is high.

Only self-hosted instances of `compass_http_v09.py` that expose `/v1/v14/*` to a network are affected. The hosted service at `compass.nautilus.social` was fixed on 2026-11-23: it binds to loopback only, and the public domain returns 404 for `/v1/*`.

### Description

Two routes of the optional HTTP server trusted the caller for identity and accepted an unconstrained project name:

- `GET /v1/v14/recall`: with `scope=user` it returned memories across projects without authentication, and a caller-supplied `X-Tenant-ID` header was accepted by the handler.
- `POST /v1/v14/ingest_obs`: it accepted a `project` value containing path-traversal sequences, so a request could place a memory file outside the intended project directory.

### Patches

Commit `17e89e78` (2026-11-23), released in 3.3.1:

- both routes require a Bearer JWT; identity is derived only from the verified token, and the legacy `X-User-ID` / `X-Tenant-ID` headers are ignored;
- the project is taken only from a server-side user-to-project mapping, and mapping entries that contain `/`, `\`, `..` or a null byte are dropped.

### Workarounds

For installations that cannot upgrade right away:

- keep `/v1/v14/*` behind an authenticating reverse proxy, and bind the server to loopback; or
- deploy from `main` at `17e89e78` or later.

### Post-fix verification against the deployed service (2026-11-28)

1. `GET /v1/v14/recall?q=test&scope=user` with no `Authorization` header and a spoofed `X-Tenant-ID` returns 401.
2. `POST /v1/v14/ingest_obs` with a valid token and the project `../../../../tmp/x` returns 403 ("project is not mapped to the authenticated user"), and no file is created outside the memory root.

### References

- Public record: https://github.com/chunxiaoxx/nautilus-compass/issues/66
- `SECURITY.md` (Hall of Fame) and `CHANGELOG.md` (Security, 2026-11-23)

### Credits

Reported by Nagizaaz Shaik through private disclosure, who also reviewed the fix commit and specified the two deployment checks above.

## 四、还开着的事

1. CVE 编号:等 GitHub 分配;分配后回读公告页确认已挂上,并转告报告人。
2. 报告人署名:等他接受;接受后回读公告页确认账号名可见。
3. 全局公告库与 Dependabot 告警:GitHub 文档写明审核后入库、最长 72 小时;21:40 实测全局库页仍是 404,属预期。
4. 联合披露复盘文稿(dev.to,报告人第一作者):他说公告上线后起草(a)(b)两节,我们写(c)节,定稿归档到 `docs/security/`。
