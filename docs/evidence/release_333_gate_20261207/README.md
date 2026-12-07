# nautilus-compass 3.3.3 发版门禁 · 2026-12-07

[实测] 全部在云机(Python 3.10.12)上做;候选是分支 `patch-3.3.3`(自 `v3.3.2` + 修复),基线是 `v3.3.2`。两棵树去掉 `vtf/`、`runtime/` 两个数据目录后送上去,同样的装法,各跑一遍全量 pytest。

**全量 pytest 对比**

| | 通过 | 失败 | 错误 | 用时 |
|---|---|---|---|---|
| 基线 v3.3.2 | 1757 | 14 | 13 | 24 分 35 秒 |
| 候选 3.3.3 | 1766 | 12 | 13 | 4 分 42 秒(模型与缓存已热) |

- 失败与错误逐条比对(`comm`):候选比基线多出的 9 个通过,是本次新增的测试(版本十处、版本写入脚本、依赖逐组核对、Smithery 配置)。
- 只在候选里失败的一条 `tests/drift/test_specificity_baseline.py::test_drift_mitigation_log_has_significant_fires`,依赖开发机上的漂移日志(要求 >100 条火警);单独跑,基线与候选都失败。不是回归。
- 只在基线里失败的三条(`test_mcp_rate_limit` 洪泛计时、`test_proof_of_recall_e2e`、`test_third_party_client` 往返)是时序抖动。
- 13 个错误两边相同:2 个收集错误是门禁没带数据目录(`vtf/lmev2_compass_memory.py`、`runtime/cloud_daemon_v32_20260930.py`);其余是门禁环境没装的可选依赖(`test_auth_mvp`、`test_email_verification`、`test_verifypack`)。

**第一轮抓到的一处**:`tests/test_extras_resolvable.py` 在 Python 3.10 上导入即败——`tomllib` 是 3.11 才进标准库的。改成 3.10 上退回 `tomli`,两棵树都改了。

**干净虚拟环境里安装 wheel**(云机,Python 3.10,先装 CPU 版 torch,环境 1.3 GB)

- `nautilus_compass.__version__` 是 3.3.3;6 个入口模块都能导入(`compass-session-search` 的 `--help` 按它自己的惯例打印用法、退出码 1,不是故障)。
- `compass-mcp` 握手:`serverInfo` 版本 3.3.3,17 个工具;11 个只读工具在没有守护进程的空环境里逐个调用都有应答(4 个如实报错),进程不崩,stderr 0 字节。
- `[daemon]`、`[http]`、`[e2ee]` 三组对这个 wheel 都能解析;`[daemon]` 在 Linux 上实际装上(rank-bm25 0.2.2、inotify-simple 2.0.1)。

**发布后回读**

- PyPI:3.3.3 的 wheel 与源码包在;元数据里 `rank-bm25>=0.2.2; extra == "daemon"`;README 里的 `mcp-name` 标记在。
- MCP 注册表:3.3.3 为最新版(2026-12-07 05:07 UTC,随 PyPI 发布自动跟上),包与托管端点两条都在。
- 云机上从 PyPI 装 `nautilus-compass[daemon]==3.3.3`:装上,版本 3.3.3,`compass-mcp` 握手回 3.3.3、17 个工具。

**没验到的**:Windows 上的干净环境安装——本机到镜像站的网络不稳,三次都没装完;3.3.2 时验过,本次改动不涉及平台相关代码。

**踩的坑**:门禁两个虚拟环境各 5.8 GB(默认从 PyPI 解析到的 torch 是 CUDA 版),把云机磁盘占到 97%,生产服务没受影响(journal 里没有 no space),但离出事很近。做法记在发布规划里:云机上建环境先装 CPU 版 torch。

**GitHub Release**:先建时说明文件里还带着"(发布前填写)"的占位——发布说明是从旧的抽取结果来的;发现后用标签里的 CHANGELOG 重新抽取并改正了说明。
