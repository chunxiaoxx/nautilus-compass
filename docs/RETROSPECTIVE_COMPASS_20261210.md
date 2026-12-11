# compass 深度复盘 · 2026-12-10

> 触发:用户 12-10"compass 问题太多了,近期发了新版本,又出现很多历史遗留问题和兼容问题,外联事项没对接跟进"。
> 本文只做三件事:摆事实(全部带坐标)、找模式、给制度建议。执行决策单列在 §8,等用户拍板。
> 证据源:两个只读探查(仓/双 clone 盘点、记忆层事故史)、组织 bootstrap API(只读)、当日实测记录。撰写时点 12-10 20:00,此后事实以各正本为准。

## 1. 总判

compass 的工程能力不弱——每一次事故都有根修、有台账、有纪律沉淀;但它处在**"治理速率 < 变更速率"**的状态:

- 一份代码散在 **≥5 处副本**(笔记本插件克隆/Projects 克隆/云端检出/Mac mini/PyPI+npm+注册表),修复在副本间传播靠"有人记得",没有机器闸。
- **12-08 的副本收敛(R32)是正确的方向、不完整的执行**:收敛了 git 副本,没清点 feat 分支上未合并的本地工作,也没把"运行中配置长在检出上"纳入盘点——直接产物就是 12-10 的一天三案(快捷命令失效、node 弹窗、状态栏探针退回两态)。
- 外联不是没做过(12/5–12/8 曾平台信箱清零),是**没有机器化的节拍**:对话框一关就断,12-08 之后沉默 45h,OGE 催办函今晚 21:03 到期。
- 版本标记有 6 个口径各说各话(plugin.json 3.3.3 / 钩子头 v2.4.0 / HUD 头 v3.0.9 / 探针 v3.1.0 / /healthz 自报 1.0.1 / daemon 无版本)。

## 2. 现状盘点:五处副本,三个口径,一次分叉

### 2.1 副本与版本矩阵(12-10 盘点)

| 位置 | 角色 | git 状态 | 版本标记 |
|---|---|---|---|
| 克隆A `~\.claude\plugins\nautilus-compass` | 生产(hooks/HUD/状态栏/快捷启动器) | main = ebbe6262 + **本地 2 提交**(a19a7c3f 启动器、e221252c 弹窗)+ 6 个未提交 .bat + _hidden_wd.vbs | plugin.json **3.3.3**;recall.py 钩子头 **v2.4.0**;HUD 头 **v3.0.9** |
| 克隆B `~\Projects\nautilus-compass` | 计划任务(审计席/邮件原文/记忆同步/warmup) | main = ebbe6262 + **另 7 个提交**(12-08~12-10 审计/Mac 配置并回;含 33b2ef2b 重生成 FRAME.yaml)+ 10 个未提交 .ps1/.bat | 与 A 同 plugin.json,但 FRAME.yaml 内容不同 |
| 云端检出(ssh cloud) | 云 daemon+BGE+MCP | 12-08 起 detach 到 origin/main,回滚包 `~/compass-ops/rollback-nautilus-compass-20261208/`,cron 只取不合并 | daemon_v33.py(10/12 fill-budget 根修**只存在于此文件,不在仓**) |
| Mac mini | 记忆主库+MCP 8097(公网入口主路)+嵌入/rerank 8400/8401 | 独立仓(路径命名空间 `/Users/chunxiao.wang/…`) | — |
| 发布面 | PyPI 3.3.3 / npm 3.3.3(备好未发,需用户 login)/ 注册表 server.json / Dockerfile / 落地页 | — | /healthz 自报 **1.0.1** |

**克隆A与B的 main 已分叉**(共同祖先 ebbe6262):A 有今天的 2 个修复,B 有 7 个 Mac/审计提交。哪个是权威没有成文答案。

### 2.2 feat/memory-gate-trio:被晾在分支上的两个月

`git log main..feat/memory-gate-trio` 顶部即 12-06 原文召回系列(6 提交)+ 11-26 HUD v3.1.0 + 11-04 R563 召回超时 + 10-20 MCP CONNECTION_CLOSED 根修 + R561 rerank 迁 Mac 等。这些修复**当前不在主干血脉**;今天的 a19a7c3f/e221252c 是手工把其中两处单点搬回 main。探针 `ops/compass_hud_probe.py`(v3.1.0)文件已随 12-08 合并进 main,但 main 的包装器( v3.0.9 )**没有接它**——半截合并状态,状态栏因此退回两态判"未响应"(今日 20:00 实测 daemon 忙时 recall 6.9s > 3s 判死线,显示假"未响应")。

### 2.3 12-08 副本收敛(R32)复盘

R32 做对的:云端检出收敛到主干并留回滚包;`ops/plugin_drift.py` 按 23 个运行文件逐字节比对;查出五件没人知道的事(云端检出分叉 12 提交、发布标签不在主干血脉、本机远端重排自 9/15 关闭、配置源竟在未跟踪 `.cache/daemon_env`、cron 拉了不重启)。
R32 漏掉的:①切主干前**没有清点 feat 分支未合并的本地提交**(原文召回系列、HUD v3.1.0 整段被晾);②没有盘点"**运行配置映射**"——profile dotsource 的 compass_start.ps1、statusLine 的包装器都长在检出上,分支一切,生产配置跟着变;③只收敛了云端与插件目录,克隆B 与 Mac 的副本演进未纳入同一节奏(B 在 12-08 之后又走了 7 个提交)。

## 3. 新版本冲击清单(12-08 切换当天起的连锁)

| 日期 | 事件 | 状态 |
|---|---|---|
| 12-08 14:31 | 工作树 feat→main,两次 FF 合并 | 收敛动作,副作用见下 |
| 12-10 | 快捷命令 vdr/compass/agent 失效(函数没了/路径死了) | 已修 a19a7c3f,15/15 实测 [OK] |
| 12-10 | 状态栏每刷新弹 node.exe 窗口(main 版包装器无 creationflags) | 已修 e221252c,哨兵实测零弹窗 |
| 12-10 | `nautilus-unattended-runner`(12-08 安装,每 15 分钟)直跑 .cmd 弹窗 | 已换 pythonw+_hidden_run 配方,18:58 触发实测隐身 |
| 12-10 | 横幅 `claude ok: False` | 独立因:settings.json NO_PROXY/no_proxy 大小写重复键崩 ConvertFrom-Json;已删,健康检查全绿 |
| 12-10 | 状态栏"记忆服务未响应"复现 | 半修状态:daemon 忙时 6.9s>3s 两态判死线;探针 v3.1.0 在 main 上未被包装器引用 |
| 待观察 | 6 个未提交 .bat(ASCII 化)+ B 克隆 10 个未提交 .ps1/.bat;外来工具(workbuddy)改动不入 git 的边界 | 未处理 |

## 4. 历史遗留问题台账(精编)

完整事故表(30+ 行,带出处)沉淀在记忆层;此处收最说明问题的条目。缩写:【C】=`~\.claude\projects\C--Users-chunx-Projects-nautilus-compass\memory\`,【D】=本仓 `docs\incidents\`。

| 日期 | 事件 | 教训落在哪 |
|---|---|---|
| 10-12 → 11-17 | fill-budget 根修**只落云端 daemon_v33.py(不在仓)**,本地同型 livelock 复发 | 修复传播无闸 |
| 自 v2.3.0 | 本地 stdio MCP 因 import 崩**三个月没起来过**(mcp_durable 包只在 Projects 仓根),云端顶着无人发现 | 没有内部消费者的基础设施坏了没人知 |
| 11-16~12-06 | 蒸馏噪声卡:冻结被证伪、闸门三轮收口;存量清理始终未做 | 噪声产生速率 > 治理速率;治标(移卡/SKIP_RE)先行,治本(后台嵌入 R2、清存量)欠账 |
| 11-18 | NFS 缓存地雷三轮:主路径修好 **fallback 还指同一坏根因** | "修复必须把 fallback 也纳入检查清单" |
| 11-19 ×3 | CI 盲区:攒批 push 中间提交从未跑 CI,R574/R575 两犯;ruff 版本未 pin 是共用放大器 | 纪律只写在档里、无机器闸必然再犯 |
| 11-26~28 | settings.json 里三条 hook `"matcher": null` 判非法→5 项目零运行痕迹 | "配置了"≠"会跑";看 transcript hook_success |
| 12-03 | Mac 关机→公网入口两天不应答(nginx 只指 Mac);云端那套好的没路由 | 单点无探针,静态 200 掩护 |
| 12-05~06 | 插件目录 daemon.py 是 2079 行旧版,缺一个月修复,整夜零注入 | 副本漂移的直接恶果(R561 同型第 4 次) |
| 06-04→12-10 | 弹窗家族 ≥5 次:console python→HUD pythonw→计划任务 WT 委托→node.exe+.cmd | 机制同一(WT 委托),每个新入口重新犯;隐藏配方正本在【H】windows-console-popup-wt-delegation |
| 06-28→12-10 | settings 被工具洗写 ≥4 次(ccswitch 全量重写、cleanup 剥段、大小写重复键) | 每种新工具触碰 settings 都重新引入一型 |

## 5. 兼容性问题清单(当前仍开着的)

1. **版本标记 6 口径**(见 §2.1),十处版本同步检查(12-07 建)未覆盖钩子头与 HUD 头。
2. 探针 v3.1.0 文件在 main、包装器 v3.0.9 未接(半截合并)。
3. `docs/agent-memory.index.md` 内部链接全部指向 Mac 命名空间(`/Users/chunxiao.wang/…`),笔记本侧按图索骥必落空。
4. 克隆A/B main 分叉 + 两克隆各有未提交改动(合计 17 个文件),无权威声明。
5. 平台侧 `identity_resolution: unbound_alias`(bootstrap 12-10 实测):注册表有 role/agent_id,身份链未绑。
6. 注册表 recipe 停在 10/19 自报(daemon v3.3.3、"schtasks 14 条"),与 12 月现状脱节。
7. PATH 里两个死条目(`plugins\marketplaces\nautilus-compass\bin`、`claude-hud\bin` 目录已不存在)。

## 6. 外联欠账(截至 12-10 20:00)

**正在到期:**
- **OGE 状态呈报催办函(函 243323):"沉默 45h,请回三问",SLA 2h,今晚 21:03 到期。** 12-08 副本收敛之后再无状态呈报。按纪律本框只读不代发,需用户拍板。

**台账在途**(`external-followups-ledger-20261127.md` + `platform-debts-stale-surfaces-20261205.md` 正本):
- CVE 分配:满 7 天+仍未分配;报告人 (c) 节已回信,整篇 dev.to 发表未动。
- A2A `#198`:12-07 首验 PASS 20/0/0,**12-13 周汇总**是下一个硬节点。
- npm 3.3.3 发布:备好,需用户本机 `npm login`。
- Glama 重建确认:需用户登录其 admin 页。
- awesome 列表 4 个 PR 从 9/9 等维护者;mcp.so/PulseMCP 收录未核成。
- 平台信箱 12-08 曾清零,12-10 出现新催办(见上);`duty-remind` 洪流(11-30 一天 776 封)根子在"催的是我方等平台确认的旧函",循环成因已报平台。

**结构性问题**:审计席只记平台未读数,**不扫 Gmail、不看 GitHub 上别人在评论下的回复**;R29(外部来信每日盘点)已立需求未见落地。12-02~05 漏三封(最久 3 天)、12-08 之后沉默 45h——同一个模式:外联节拍挂在"有人开着对话框想起来"上。

## 7. 复发模式归纳(十条,按杀伤面排序)

1. **修复落在一份副本,别处永远不知道**(最大族):fill-budget 只落云端、插件旧 daemon 整夜零注入、mcp_durable 三个月、content-hash 修复未随版本发布。
2. **红灯先证伪探针——假警报被当服务故障**(频率最高):12+ 次,每次新探针重新犯一次口径病。
3. **"注册/配置了"≠"会跑"**:matcher:null、禁用的一次性 watchdog、plist 还在加载目录、MSYS kill 假动作。
4. **只看一处证据下"死了/丢了/没进展"结论**:工作区≠HEAD、GitHub≠活仓(3 次)、CI 盲区(2 次)、云端停旧提交就地改文件。
5. **同端口/同名/同键冲突**:双 daemon ≥4 次、NO_PROXY 大小写键、R 编号撞号、Mac 双轨桶。
6. **弹窗家族换进程名复发**:机制同一,每个新入口重新套配方;已修的修复还会随分支切换丢失(与模式 1/4 叠加)。
7. **主路径修好,fallback 还指坏根因**:NFS 三轮;"逐层枚举,换顶层 symlink≠本地化"。
8. **噪声产生速率 > 治理速率**:预算/闸门先行,清存量与后台嵌入长期欠账;每次召回超时事故都是这笔欠账的侧面。
9. **单点依赖无探针**:Mac mini 一台机承四个角色,关机两天没人知道;云 daemon 瘫痪 19h 无人察觉同构。
10. **度量口径漂移与自报文化**:过期读数、就近取值、注释当承诺;每条对抗纪律都由一次事故付费写成。

**共性根因只有一句话:纪律由事故写成、写在档里,但没有一样东西在机器上拦着再犯。** R32 是最近的一次集中治理,但它自己漏了"未合并清点"和"运行配置映射"两步——治理动作也需要清单和健康门。

## 8. 制度建议(全部可在现有资产上长出来)

| # | 建议 | 载体(已有) | 量级 |
|---|---|---|---|
| T1 | **变更协议一页纸**:任何检出/分支/部署变更前,跑"三清点"(feat 未合并提交、运行配置映射表、各克隆未提交改动);变更后跑健康门三探(hook 注入一次、状态栏渲染、快捷命令解析)+ plugin_drift.py | plugin_drift.py、回滚包先例、登记表 | 半天 |
| T2 | **版本单一来源**:钩子头 PLUGIN_VERSION、HUD 头、/healthz 改为读 plugin.json | 十处版本检查(12-07)扩展两处 | 2h |
| T3 | **外联机器闸**:审计席每日一轮加 Gmail+GitHub 扫描(现成命令在台账);bootstrap 未读函带 deadline 进 HUD;R29 落地 | gmail_recent_inbound.py、platform_mail.py、审计席 | 半天 |
| T4 | **探针验收制**:新探针必须带阴性对照 + 三态分级(正常/慢/未响应),hud_probe_selftest.py 为模板 | v3.1.0 探针已在 main,包装器接上即闭环 | 2h |
| T5 | **修复传播闸**:hotfix 落地必答"这个修复存在于哪几份检出",plugin_drift 扩展到云端与 Mac | 登记表 service_registry | 半天 |
| T6 | **外来 AI 助手边界**:workbuddy/切换器类工具改配置须入 git 或留 .bak+登记;settings 触碰后跑 claude_health | settings-wipe 系列教训 | 约定 1 页 |

## 9. 决策清单(等用户)

| # | 决策 | 建议 | 期限 |
|---|---|---|---|
| D0 | OGE 21:03 到期是否回函 | 建议按三段式回(改进增量如实报今日三修一验+复盘正本,阻塞写"副本收敛执行缺清点步骤,已立 T1") | **今晚** |
| D1 | feat/memory-gate-trio 处置 | 建议合并回 main(254 提交里 ~15 个是有价值的本地工作,含原文召回系列;其余是历史包袱),合并后再删分支 | 本周 |
| D2 | 克隆A/B 分叉与 17 个未提交文件 | 建议 B 的 7 提交合入 origin 后 A 拉齐;两克隆未提交的 .bat/.ps1 改动逐个判定 commit/revert | 本周 |
| D3 | unattended-runner 降频/暂停 | 队列一直空,建议降到每小时或停用至有工单 | 随手 |
| D4 | npm 发布与 Glama 确认 | 需要用户本机操作(npm login / admin 页) | 本周 |
| D5 | 注册表 recipe 刷新 + unbound_alias 绑定 | 建议随下一次状态呈报一并自报 | 本周 |

## 10. 本次复盘的证据坐标

- 仓盘点:双 clone git log/status、`ops/service_registry.json`(14 服务)、`ops/OPS_CHANGELOG.md`(实为 new-api 中转站记录,非插件 changelog)、plugin.json/recall.py/HUD 头版本、`docs/agent-memory.index.md`
- 事故史:`~\.claude\projects\C--Users-chunx(-Projects-nautilus-compass)?\memory\` 全量 + 本仓 `docs\incidents\`
- 外联:`~...\memory\external-followups-ledger-20261127.md`、`platform-debts-stale-surfaces-20261205.md`、bootstrap API `data.mailbox`(12-10 19:03 函 243323)
- 当日实测:三修一验的提交(a19a7c3f、e221252c、计划任务动作)、哨兵输出、claude_health 全绿读数、recall ping 3s 超时/10s 6.9s ok
