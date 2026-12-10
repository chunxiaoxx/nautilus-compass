# Compass 只读恢复验收交接 · 2026-12-08

## 本轮目标

在此前会话反复卡顿、重连的背景下，确认当前记忆入口是否可读、运行时是否与仓库一致，并为下一轮留下可复核的单项证据。本轮只做本机和已存在 SSH 转发的读操作；未重启 daemon、未部署、未发送外部消息。

## 身份与边界

- owner: compass
- task: runtime-authority-and-v14-boundary-readback-20261208
- acceptance: daemon 的 liveness、功能可用性、运行时来源/哈希、v14 未认证边界分别有独立读回；不把端口存活写成 ready。

## 证据

### daemon 9876

- [实测] `127.0.0.1:9876` TCP 可连接，`{"action":"ping"}` 返回 `ok=true,pong=true`，runtime pid `2314`。
- [实测] 同一 daemon 的功能探针返回 `functional_model_ok=true`，`rerank_endpoint=127.0.0.1:8401`，说明当前进程可完成模型级探针。
- [实测] `doctor.py --json` 返回 `ready=false`，唯一 reason code 为 `runtime_authority_mismatch`。
- [实测] 仓库 daemon 哈希为 `sha256:1ae418cca4c0cd1a4dad2499f1a90432abc3217808f2c6fe5a775651cecb425e`；运行 daemon 哈希为 `sha256:bf52cf66d7c9f59e5944ea45ba883c35e5f5da4a14f6b071b6deb9eb2fdbb1cc`。
- [实测] 运行来源为 `/Users/chunxiao.wang/.claude/plugins/nautilus-compass`，运行 Python 为 `~/.local/share/uv/python/cpython-3.12.15-macos-aarch64-none/bin/python3.12`；仓库 doctor 模块来自当前仓库 `.venv`。

### v14 鉴权边界

- [实测] 通过现有 `127.0.0.1:8770` 转发请求 `/v1/v14/recall`，无 Authorization 返回 HTTP 401，响应为 `auth required (Bearer JWT)`。
- [实测] 同一请求只携带伪造 `X-User-ID` 仍返回 HTTP 401。
- [实测] `tests/test_v14_auth_boundary.py` 为 `9 passed`。
- [实测] `compass_http_v09.py` 可编译，`git diff --check` 通过。

### 测试环境缺口

- [实测] 合并运行 `tests/test_v14_auth_boundary.py tests/test_v14_poi_emission_patch.py` 得到 `16 passed, 1 failed`；失败发生在测试临时执行 patched module 时导入 `fastapi`，当前 `.venv` 未安装该依赖。该失败不能归因于 v14 鉴权逻辑，也不能据此宣称全套测试绿。

### 运行时与仓库差异登记

- [实测] `ops/launchd/com.nautilus.compass-daemon.plist` 的 `ProgramArguments` 使用仓库 `.venv/bin/python`，但脚本入口是插件副本 `/Users/chunxiao.wang/.claude/plugins/nautilus-compass/daemon.py`；当前 PID 2314 与该配置一致。
- [实测] `daemon.py` 两份文件均为 2264 行，唯一 diff 是鉴权失败分支的注释措辞；代码哈希仍不同，因此不能把它们当作同一字节版本。
- [实测] 运行副本 `recall.py` 为 1634 行，仓库版为 1767 行；运行副本缺少仓库中的 `_bump_reinforce_in_frontmatter`、`reinforce_on_recall_hit` 和 `apply_tier_weight` 生命周期/分层权重实现。
- [实测] 运行副本 `mcp_server.py` 为 2701 行，仓库版为 2736 行；运行副本缺少 `_is_auto_journal_flood`、默认项目 60 秒缓存及对应 `resolve_project` 过滤逻辑。
- [推断] 该分叉会让新会话实际使用旧的 recall/mcp 行为，即使仓库测试覆盖了较新的实现；它是版本一致性问题，尚不足以单独证明卡顿或重连的唯一根因。

## 结论

- [实测] 记忆 daemon 当前“活着且功能探针可用”，但不满足运行时权威一致性，因此状态为 `liveness=pass, functional_probe=pass, authority=fail, ready=false`。
- [实测] v14 未认证/伪造身份边界在当前转发入口被拒绝；这只证明当前入口读回，不替代所有部署副本或消费者回读。
- [推断] 运行时与仓库哈希分叉可能使新会话继续读取旧行为或旧配置，是后续卡顿/重连排查的高价值线索；尚不能单凭该分叉证明重连根因。

## 剩余问题与下一动作

1. 在明确授权重启/部署前，保留当前运行态，不替换 daemon。
2. 已完成运行插件版本与仓库 HEAD 的逐文件差异登记；下一轮确认插件发布物的预期来源和回滚点，随后再决定是否需要受控重启和独立回读。
3. 为 `.venv` 的 `fastapi` 依赖做环境修复或隔离测试配置，并重新运行 POI 补丁测试；环境修复完成前保留该负结果。
4. 外部 ARMA 复算仍是交接档列出的下一件，但需要真实外部消费者，当前未执行外发。

## Codex 可用性复核增量 · 2026-12-08

- [实测] 基础网络诊断通过，但外部 CLI `0.166.0` 与 ChatGPT.app 内置 CLI `0.174.0-alpha.17` 版本分叉；`codex app-server daemon version` 无法连接本机控制 socket，不能证明受管 app-server 已接管。
- [实测] 禁用 daemon/plugin 的两个最小 READY 探针（`gpt-6-astra/xhigh`、`gpt-6.2-sol/low`）均在 60 秒内超时；修正过一次参数位置后仍复现，因此不是单一模型名称或 Compass MCP 才能解释的失败。
- [实测] `~/.codex/logs_2.sqlite` 在 12-07 至 12-08 记录 531 次 `Selected model is at capacity`，覆盖多条模型线，客户端每次按约 300–375 秒退避并最多重试 5 次；同批还出现 Compass MCP HTTP 401 和 startup pending。
- [实测] app-server daemon 日志有 2026-11-11、2026-11-30 的模型列表刷新超时。
- [实测] 用户提供的 CSDN 方案主张禁用 WebSocket/改代理；本机 WebSocket 握手为 HTTP 101，未采用该方案，避免把有效网络路径改坏。
- [实测] 桌面内置 CLI 在项目目录 25 秒未返回 READY，并报告 `UserPromptSubmit Failed`；从 `/tmp` 使用临时 `CODEX_HOME`、关闭 MCP/插件后仍在 20 秒内无 READY。CLI 可以绕开桌面界面和项目 hook，但当前仍不能绕开服务端推理/容量阻塞。
- [结论] 当前 Codex 症状的直接证据是服务端容量拒绝与长退避重试；版本分叉、MCP 401 和控制 socket 缺失是放大因素候选。此处不把网络 HTTP 405/WS 101 可达性误写成模型推理成功。
- [边界] 本轮仍未重启 Codex、未替换 daemon、未修改配置、未恢复 Compass 旧值守循环；下一动作应是得到明确授权后做一次版本/守护进程对齐的最小可回滚实验，并立即复跑单次短 READY 探针。

## 代理链路增量 · 2026-12-10

- [实测] sing-box TUN `utun5` 将 OpenAI/Codex 域名送入 mihomo `127.0.0.1:7890`，mihomo `PROXY` 组此前固定为 US03。
- [实测] 直连 ChatGPT 目标超时，代理 HTTPS 返回 200；sing-box 日志有多次 20–30 秒 SOCKS `EOF` 和请求拒绝，说明 US03 链路会造成流式连接断开。
- [实测] mihomo `AUTO` 健康测试的日本节点延迟低于 US03；已把运行时 `PROXY` 组切到 `AUTO`，最新 ChatGPT 请求走日本 JP02，HTTPS/TLS 实测约 0.16–0.18 秒。
- [结论] 当前卡顿是代理链路异常与 Codex 服务端容量/退避叠加。运行时切换是可回滚止血，配置文件尚未持久化修改，重启 mihomo 后可能回到原选择。

## 复现命令

```text
.venv/bin/python doctor.py --json
.venv/bin/python -m pytest -q tests/test_v14_auth_boundary.py
python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",9876),3); s.sendall(b"{\"action\":\"ping\"}\n"); print(s.recv(4096).decode())'
```
