# 副本收敛方案(需求 R32)· 2026-12-07

[实测] 全部读数是 12/7 晚只读取得的,没改云端与本机任何文件。

## 一、查到什么

**云端检出 `/home/ubuntu/nautilus-compass`**:停在 `b2c28456`(11/23),落后主干 964 个提交。三个"本地改动"没有一处是没入库的活:

| 文件 | 云端工作副本 | 对照结果 |
|---|---|---|
| `daemon_v33.py` | mtime 11/28 | 与主干当前版本**逐字节相同**(11/28 拷上去的新版) |
| `mcp_server.py` | mtime 11/27 | 11/27 的旧上游状态;比检出多 25 行,主干里都有;比主干少 131 行(原文召回工具块等)和旧版本号 3.3.0。**逐行核过,本地独有 0 行** |
| `ops/ali30q/ali_matrix_runner_v2.py` | mtime 10/25, CRLF | 与主干**只差换行符**,内容相同 |

→ 快进不丢任何东西。16 个未跟踪文件全是备份与旧产物(`daemon*.bak_*`、`daemon_v32.py`、`mvp_users.db`、`runs/`、`surprise_audit/`、根目录一份测试文件——主干 `tests/` 里已有);服务不引用它们。

**哪些服务从这个检出跑**:`compass-mcp-http`(8097,公网入口的回落目标)、`compass-mcp-tcp`、`compass-bge-daemon`、`compass-judge-status`。系统 Python 里新代码要的依赖都在(fastapi、uvicorn、yaml、numpy、jose、jwt、psycopg2、mcp、rank_bm25、psutil 实测 ok)。

**第四份副本,不在检出里**:`/home/ubuntu/compass`——5 月的普通目录(不是 git 检出),`compass` 网关服务从那里跑(`127.0.0.1:8770`,`compass_http_v09.py` 自报 1.0.1,文件 mtime 11/23)。**它是流量最大的一份:近 24 小时 1,500 次请求**(`POST /v1/v14/ingest_obs` 813、`GET /v1/v14/recall` 610、`/v1/auth/login` 45、`/v1/drift_check` 31)。nginx 不转它,只本机可达;四个负向探测现在都是 401。数据库在 `/var/lib/compass/compass.db`、密钥在 `/etc/default/compass`,都不在那个目录里。

**本机插件目录**:在 `feat/memory-gate-trio` 分支,2026-06-07 从 main 分出去,39 个提交、+6,187 行;另有 3 个未提交文件。逐文件对照当前主干:

- 只此一份、主干没有的:`hook.sh`(主干里是 25 行的旧壳)、`daemon_start.sh`、`compass_hud_probe.py` 与 `compass_hud_wrapper.py` 的现有版本、两个本机脚本 `ops/compass_forward_watchdog.ps1`、`ops/compass_start.ps1` 的本地改动、隐藏窗的 `_hidden_wd.vbs`,以及 `docs/…2026-07-06-compass-mcp-standard-remote-fastmcp.md`。
- 两个血脉、各走各的:`daemon.py`(插件那份带 Windows 修复,2079 行;主干 2264 行,11/23 之后默认把嵌入外移到 Mac)、`recall.py`、`stop_hook.py`、`mid_session_hook.py`。
- 插件是旧上游副本、主干更新:`install.sh`(主干有 v1.1 的真写入修复,插件没有)、`cli.py`、`session_writer.py`、`__init__.py`、`compass_http_v09.py`、`mcp_http_server.py`。

## 二、做法(三段,每段可单独停)

### 阶段一 · 云端检出快进到 v3.3.3(生产,白天做;停机约 1 分钟,只动两个服务)

1. **备份**:三个改过的文件与 16 个未跟踪文件打一个包,放 `~/compass-ops/rollback-nautilus-compass-<日期>.tgz`;记下回滚点 `b2c28456`。
2. **干跑(不碰生产)**:同一台机的临时目录里克隆 v3.3.3,用系统 Python 在备用端口 8098 起一个 `mcp_http_server`,带同一份令牌文件。要看到:握手回 3.3.3、18 个工具;不带令牌 401;用现有只读令牌召回成功(令牌只在云机内部用,不打印)。
3. **切换**:三个文件恢复成检出原样(内容都在主干,备份里有)→ `git fetch` → `git merge --ff-only v3.3.3`(未跟踪文件不动)→ 只重启 `compass-mcp-http` 与 `compass-mcp-tcp`。**守护进程不重启**:它的文件快进前后一个字节不差,重启要冷加载约 100 秒。网关与 judge-status 不动。
4. **验证**:两个服务 active;8097 握手 3.3.3、18 个工具;`POST https://compass.nautilus.social/mcp/` 回 401;云端用现有令牌召回成功;`/v1/v14/recall` 在 8097 上 404;重启后 5 分钟 journal 无 ERROR;审计席登记表相关行绿。
5. **回滚**:检出回到 `b2c28456`,把备份包里的三个文件放回,重启同样两个服务。触发条件:握手不过、401 变成 200、带令牌召回失败、错误刷屏。
6. **收尾**:未跟踪的备份归档到 `~/compass-ops/`(不删);登记表加两行——"云端检出的提交 = v3.3.3""插件运行的文件与仓库逐文件一致"。

### 阶段二 · 插件目录改回主干的检出(只动本机,随时可做)

1. 在隔离工作树里把"只此一份"的逐个并回主干:`hook.sh`、`daemon_start.sh`、HUD 两个文件、两个本机脚本、vbs、那份文档;`daemon.py`、`recall.py`、`stop_hook.py`、`mid_session_hook.py` 做三方合并(基线 = 分叉点 `45d32a9`)。
2. 合并时守一条:**本机默认行为不能变**。主干那份 `daemon.py` 11/23 之后默认把嵌入外移到 Mac,Mac 现在关着;并回去的版本在本机要照旧本地嵌入。做完当场跑钩子三种情形、召回一次、HUD 探测一次。
3. 插件目录切成主干的检出(固定在某个提交);`ops/deploy_verbatim_to_plugin.py` 退役,换成审计席一行"插件与仓库逐文件一致"。README 里"克隆到插件目录"的装法照旧成立。

### 阶段三 · 网关那份 5 月的目录(流量最大,单开一个窗口)

1. 先弄清谁在打 8770(本机哪个服务,还是经 autossh 隧道):看 access log 的来源。
2. 把单元的 `WorkingDirectory` 指向快进后的检出,先在备用端口 8771 干跑,同一个请求两边对比状态码与响应形状;锚点文件用哪一份要先定(那个目录用的是 5 月的 `anchors_platform_base.json`)。
3. 一致再切;切目录不动数据(库与密钥都在目录外)。回滚 = 把 `WorkingDirectory` 改回去。

## 三、顺序

阶段一明天白天做;阶段二的并文件可以晚上做,不碰线上;阶段三等阶段一稳一天再说。
