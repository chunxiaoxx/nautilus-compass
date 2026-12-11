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

## 复现命令

```text
.venv/bin/python doctor.py --json
.venv/bin/python -m pytest -q tests/test_v14_auth_boundary.py
python3 -c 'import socket; s=socket.create_connection(("127.0.0.1",9876),3); s.sendall(b"{\"action\":\"ping\"}\n"); print(s.recv(4096).decode())'
```

## 后续增量（未并入本档）

- 2026-12-08 晚 Codex 运行链路复核（CLI 版本分叉、531 次模型容量拒绝、MCP 401）与 2026-12-10 代理链路止血（mihomo PROXY 组 US03→AUTO）见同日回顾卡 [REVIEW_DIALOGS_20261208.md](REVIEW_DIALOGS_20261208.md) 第 58–86 行；这两段增量原写在 Mac 分支的本档副本里，2026-12-11 并回主干时改以本指针接续。
