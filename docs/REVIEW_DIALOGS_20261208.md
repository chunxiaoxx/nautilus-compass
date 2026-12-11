# Compass 对话工作回顾与继续推进卡 · 2026-12-08

## 目的

核对最近 Codex 与 Claude Code 对 Compass 主线的实际工作状态，区分已完成、仅自报、当前阻塞和下一项动作。对话列表、仓库文件、运行进程和记忆文件是不同证据源，本卡不把其中任何一个单独当作任务完成证明。

## Compass 主线当前判定

- [实测] 记忆 daemon 9876 仍可 ping，模型功能探针可用，v14 未认证边界返回 401；但运行时与仓库存在 authority mismatch，整体仍不是 ready 状态。
- [实测] launchd 加载的是 `~/.claude/plugins/nautilus-compass/daemon.py`。运行版 `recall.py`、`mcp_server.py` 落后于仓库版，缺少部分生命周期、分层权重、默认项目过滤和缓存逻辑。
- [实测] 外部 ARMA 复算路径已经写成 VerifyPack 交接，但真实外部消费者回执仍不存在；Compass 自己的 8/8 复算不能升级为外部验收。
- [实测] 当前工作树存在其他未提交运行态/交接文件，本卡只新增本回顾文档，不清理或覆盖他线修改。

## Codex 对话情况

### 当前对话面

- [实测] Codex 最近列表中同时有 5 个 Compass 组织仓库的 active 线程：Compass、V5、Flywheel、Core、创投日报；它们使用几乎相同的“继续近期工作/回顾”标题。
- [推断] 多个相同标题的 active 线程增加了重复盘点、重复调用、上下文混淆和额度消耗的风险。列表状态只能证明线程被标为 active，不能证明它们各自有新产出。

### Compass 旧主线线程

- [实测] 线程 `01a22600-4b55-75d3-94fd-09da1203820a` 标题为“Compass 主线继续”，当前 app 状态为 `notLoaded`。
- [实测] 该线程最后一段自报在隔离 worktree `nautilus-compass-continuity-rc1` 完成了 Context/Evidence/Handoff/Manifest 和 M01–M08 回放，提交 `08bb30e8`，共享主工作树未合并。
- [实测] 同一线程明确把“独立消费者采用回执”留作 RC1 外部门；因此它的“完成”只适用于隔离环境的本地连续性证据，不等于组织消费者采用或客户验收。
- [结论] 该线程应作为历史证据保留，不作为当前运行容器继续追加长上下文。

### Codex 卡顿/重连线程

- [实测] 线程“Codex任务失败排查”记录了用户反馈：思考超过半小时、反复 reconnecting、最后失败。
- [实测] 该线程提出 `codex doctor --network-only --summary --json` 和禁用 daemon/plugin 的最小 `READY` 探针，但当前没有看到这两项在用户 Mac mini 上的回读结果。
- [不可验] 目前无法仅凭该线程判断根因属于 OpenAI 账号/路由、代理或 SSH 中转、CLI 本地环境、旧长线程，还是多因素叠加。

## Claude Code 情况

- [实测] Compass 项目的 Claude Code JSONL 会话最近一批集中在 2026-11-23；没有发现 2026-12 的新 Compass 会话文件。
- [实测] 11-23 的记录包含模型不存在的 400 错误；11-19 至 11-23 多个值守会话出现 429（Token Plan/模型额度或上游熔断）错误。
- [实测] Claude memory 仓库在 2026-12-08 仍有自动 checkpoint，但该 checkpoint 只更新已有记忆卡，不等于 Claude Code 在当天完成了新的 Compass 工作。
- [实测] 11-23 前的 Claude 值守记录确实留下过 CI 修复、A2A 只读复算、洪水项目过滤等工程产出；这些是有日期坐标的历史证据，不能当作当前 Claude 进程仍在运行的证明。
- [实测] `runtime/loop/STOP` 明确记录旧值守循环已于 2026-12-08 正式停用，最后一轮为 11-23；因此没有新 Claude 值守轮不是“漏报”，而是当前停线决定的结果。
- [结论] Claude Code 当前应视为“历史产出可读、近期执行不可证实”，不能继续沿用旧值守轮的自报状态。

## 问题归纳

1. **对话身份和工作树没有强绑定。** Codex 列表的 active/notLoaded、Claude 的 JSONL、仓库工作树和 daemon 运行副本分别代表不同状态。
2. **重复线程放大资源消耗。** 多个仓库同时开着同标题工作，容易重复读回、重复提交或互相覆盖判断。
3. **运行代码与仓库代码分叉。** 即使 Codex 或 Claude 写入仓库，9876 仍可能继续跑插件旧副本。
4. **自报完成缺少消费者回执。** RC1 和 ARMA 都已有本地证据，但外部采用仍未核实。
5. **模型/额度故障与业务故障混在一起。** Claude 的 400/429、Codex 的重连失败和 Compass daemon 的 authority mismatch 需要分层排查，不能用一个“服务正常”概括。

## 本轮决定与下一项

- [实测] 本轮已完成对 Codex/Claude 近期状态的只读回顾，并把证据写入本卡。
- [边界] 不自动关闭或归档线程，不修改 Codex/Claude 配置，不重启 daemon，不发送外部消息。
- [下一项] 只保留一个新的短 Codex Compass 工作回合，先执行本机 `READY`/连接诊断和仓库状态回读；Claude 侧先不启动旧值守循环，等待有明确模型与额度可用证据后再开短回合。
- [验收] 下一项必须同时给出：客户端/线程 ID、仓库 HEAD 与工作树状态、连接诊断原文摘要、是否调用 daemon、以及独立文件证据。缺任一项则保持 `not_computable`。

## 本轮 Codex 运行链路复核 · 22:00 左右

- [实测] `codex doctor --network-only --summary --json` 返回 `overallStatus=ok`：配置可解析、系统代理直连、ChatGPT 后端 HTTP 405（仅作可达性回执）、WebSocket HTTP 101；因此“完全断网”不能解释全部症状。
- [实测] 外部 CLI 为 `codex-cli 0.166.0`，ChatGPT.app 内置 CLI 为 `codex-cli 0.174.0-alpha.17`；两套客户端不在同一版本线上。项目配置选中 `gpt-6-astra`，全局配置的推理强度为 `xhigh`，项目层为 `medium`，存在额外的行为差异来源。
- [实测] 两个禁用 daemon/plugin 的最小 READY 探针均未在 60 秒内返回：默认 `gpt-6-astra/xhigh` 与显式 `gpt-6.2-sol/low` 都是超时。第一次探针曾把 `-a` 放在 `exec` 后导致参数语法错误；修正参数位置后的两次结果才是这里记录的超时证据。
- [实测] 当前桌面日志在 2026-12-07 至 2026-12-08 记录了 531 次 `Selected model is at capacity. Please try a different model.`；涉及 `gpt-6.2-astra`、`gpt-6-astra`、`gpt-6.1-terra`、`gpt-6.2-sol`、`gpt-6-luna` 等多条模型线，客户端每次按约 300–375 秒间隔自动重试，最多 5 次。该模式直接解释了“长时间卡住、反复 reconnecting、最后失败”。
- [实测] 同一批日志还出现 Compass MCP 初始化 HTTP 401，随后 `MCP server unavailable ... startup still pending; omitted from this turn`；这会拖慢或降级 Compass 工具预热，但与模型容量拒绝是两条独立故障链。
- [实测] `codex app-server daemon version` 无法连接 `/Users/chunxiao.wang/.codex/app-server-control/app-server-control.sock`；当前没有证据证明本机受管 app-server daemon 已正常接管，不能把 CLI 的网络通过等同于桌面会话可用。
- [实测] app-server daemon 日志在 2026-11-30 有 13 条“刷新可用模型请求超时”，此前 2026-11-11 的旧日志还有 2 条同类记录；这与“模型列表加载不稳”相互印证，但不能单独证明 12 月全部失败都由它造成。
- [实测] 对用户提供的 CSDN 方案做了针对性验证：文章建议通过代理或 `supports_websockets=false` 绕过 WebSocket；本机 `doctor` 已实测 WebSocket HTTP 101，且失败日志明确是模型容量拒绝，所以没有把第三方代理配置写入 Codex。
- [实测] 桌面内置 CLI 在 Compass 项目目录中 25 秒未返回 READY，输出还出现 `UserPromptSubmit Failed`；改从 `/tmp`、临时 `CODEX_HOME`（只复制本机登录态，未改正式配置）、关闭 MCP/插件后，20 秒仍未返回 READY。由此可把项目 hook/MCP 与纯推理链路分开：前者会放大启动问题，但纯 CLI 仍受服务端响应/容量链路影响。

### 当前判定与边界

- [结论] 当前最主要的阻塞是服务端模型容量拒绝叠加客户端长退避重试；网络基础可达，但推理请求不能及时拿到可用容量，因此不能把问题归咎于 Compass 代码或单一选中模型。
- [推断] 桌面内置 CLI 与外部 CLI 的版本分叉、app-server 控制 socket 缺失、Compass MCP 401 可能放大启动和上下文恢复问题；需要在受控版本对齐或重启前再做一次短探针验证，当前不自动执行这些有中断风险的动作。
- [不可验] 仅凭本机日志无法确认 OpenAI 账户侧的容量策略、租户限流或区域路由；这需要服务端/账户侧回执。
- [边界] 本轮只读诊断，未重启 Codex、未替换 daemon、未修改配置、未触发旧 Compass 值守循环。

## 代理链路复核与实时止血 · 2026-12-10

- [实测] 系统代理环境变量为空，macOS 系统代理仅保留本地例外；mihomo 进程 PID 303 正常运行，监听 `7890/7892/9090`。sing-box PID 1150 启用 TUN `utun5`，默认把流量送入 mihomo `7890`。
- [实测] sing-box 路由把 `openai.com`、`chatgpt.com`、`ws.chatgpt.com`、`ab.chatgpt.com` 等域名送到 `airport-hop -> 127.0.0.1:7890`，再由 mihomo 的 `PROXY` 组转发。此前该组固定选择 `🇺🇸 美国-US03【优化】`。
- [实测] mihomo 日志在 2026-12-10 记录大量 Codex 相关域名经过 US03；sing-box 错误日志出现多次 20–30 秒 `outbound/socks[us-out]: EOF`，以及 SOCKS 请求拒绝。这些失败会让 WebSocket/流式响应断开，Codex 随后进入长退避。
- [实测] 直连 `chatgpt.com` 会命中 `118.184.78.78:443` 并超时，说明当前网络不能把 OpenAI 流量直接放行；代理是必要路径。
- [实测] mihomo API 的 `AUTO` 组对 `chatgpt.com` 的健康测试显示日本节点约 66–85 ms，美国 US03 约 176 ms。已通过本机 mihomo API 将 `PROXY` 组从 US03 切换到 `AUTO`，切换前后均未改写配置文件。
- [实测] 切换后 `curl https://chatgpt.com/` 仍返回 HTTP 200，TLS 握手约 0.16–0.18 秒；最新 mihomo 日志显示请求已走 `🇯🇵 日本-JP02|v202611`。
- [结论] 当前慢速的直接放大因素是 sing-box TUN 经 mihomo 固定 US03 的双层代理链发生 SOCKS EOF。OpenAI 服务容量拒绝和 Codex 多线程退避仍是并行因素，不能只靠换节点宣称全部修复。
- [边界] 本轮只做了 mihomo 运行时代理组切换，原 US03 选择仍可通过 API 恢复；未删除节点、未改订阅、未重启网络服务。

## 证据坐标

- Codex 对话索引：Codex app `list_threads`，2026-12-08 只读回读。
- Compass 旧主线：Codex thread `01a22600-4b55-75d3-94fd-09da1203820a`。
- Codex 失败排查：ChatGPT conversation `6b17baa5-77e8-83e9-b8f5-be54106f8993`。
- Claude 会话目录：`~/.claude/projects/-Users-chunxiao-wang-Projects-nautilus-compass/*.jsonl`。
- Claude memory checkpoint：`~/.claude/projects/-Users-chunxiao-wang-Projects-nautilus-compass/memory/.git`。
- 运行时与仓库差异：[RESTART_HANDOFF_MAC_20261208.md](RESTART_HANDOFF_MAC_20261208.md)（Mac 分支原名 RESTART_HANDOFF_20261208.md，2026-12-11 并回主干时主干版已带 MAC 后缀）。
