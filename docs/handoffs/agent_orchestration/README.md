# T2-J Codex 交接包

## 当前状态

- 任务：`T2-J-CODEX-001`
- 注册表状态：`ready_for_codex`（注册表哈希被冻结包锁定，未改动）；**Codex 实现席已交付离线 `tested` 候选，正式重放未执行**
- 注册表 SHA-256：`b97e0d55ae38850aa1521af456234862eb05ba8a2c9608269487586ba68ef77f`
- 当前 T2-J 离线候选：研究仓 PR #1 `codex/t2-j-codex-001` @ **`d50cd67427c3bf8e567636918a47bd2af7b799fe`**（`mergeable_state=clean`）
- 当前候选 `PACK_MANIFEST.json` SHA-256：`094d8c0dd087755330fcdfbbadb72628953455066244af53917e9c60aded20a3`（PR 正文仍引用旧头 `2f1b107` / 旧清单 `2ad187…`，以分支头与本清单摘要为准）
- 整合席复核：Kimi 已在 PR #1 登记跨模型离线技术复核与反例（离线 `tested` 成立；正式独立复核席、正式执行席、免费额度三项回执均待 `user_gate` 确认）
- VMOL-L1 来源更正：PR #2 `11322b71` 核对成立；legacy CSV 第 49 行错位为 Kimi 转录损坏，原始 CSV（SHA-256 `ad550571…`）16 行候选池均值为 `0.7134195963541666`，旧 `0.7088623046875` 作废
- L0→L2 复算与 T2-J 独立，不解冻 L3；`L3-DIAG-001` 保持 `blocked_pending_t2`
- 正式独立执行窗口：2027-01-04 至 2027-01-10 UTC（三项前置回执齐备后才可执行）
- 当前正式模型调用与付费：0

## 交接内容

- `agent_tasks.json`：任务、席位、范围、预算、终点、禁止事项与交付物（哈希已锁定，暂勿修改）。
- `T2J_CODEX_PROMPT.md`：Codex 执行合同。
- `orchestrator.py` / `test_orchestrator.py`：注册表校验与 6 项测试。
- `KIMI_QA_UPDATE_20270101.md`、`KIMI_INPUT_AUDIT_PREP_20270101.md`：早期 v3 预检与审计准备记录。
- `KIMI_VMOL_L2_REPRO_20270102.md`：L2 全量复算证据。
- `KIMI_VMOL_L0_L1_REPRO_20270102.md`：L0/L1 复算记录（其中 legacy CSV 口径已被下述复核更正）。
- **`KIMI_PR1_PR2_REVIEW_20270102.md`：本轮最新同步——PR #1/#2 精确位置、哈希核验、反例、三项前置回执状态与 legacy 更正。**

## 给 Codex 与执行席的边界

1. T2-J 包改动只限 `docs/t2_rerun_pack/`；不改主要终点、冻结输入、提示词、凭据、端点或模型。
2. 正式执行前必须补齐：独立复核签认、独立非 audit 执行席与唯一受管声明目录、Kimi/MiniMax 免费额度确认。
3. 全局只签发一个 `budget_ref`，固定唯一绝对输出路径；程序本地 `.reserved` 不能跨声明目录或跨机器防重复。
4. 正式验收必须检查受管 `.manifest.json` 与 `identity_sha256 = e4a16c620adf4e9d93c28241ad829b0d8538d093ac65f71d790a1f581ed8713f`；拒绝 `n_selected=null` 的无清单摘要。
5. 遇 401/403/配额不足或需付费，停止对应通道并保留原始记录，不付费、不换凭据、不静默重试。
6. L3 继续保持 `blocked_pending_t2`；未获用户批准不外发、不清偿。
