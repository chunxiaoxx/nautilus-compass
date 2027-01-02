# T2-J Codex 交接包

## 当前状态（2027-01-02 合并后更新）

- 任务：`T2-J-CODEX-001`
- 注册表状态：`ready_for_codex`（注册表哈希被冻结包锁定，未改动）；**Codex 离线包已合并入研究仓 `main`（离线 `tested`），正式重放仍未执行**
- 注册表 SHA-256：`b97e0d55ae38850aa1521af456234862eb05ba8a2c9608269487586ba68ef77f`（合并后 `agent_tasks.json` blob `9dfeab4d…` 未变）
- PR #1：**已按用户授权 merge**，merge commit **`16011e007b008afaea6e8709894eac15ab8e8cdf`**；合并来源头为 `codex/t2-j-codex-001` @ `d50cd67427c3bf8e567636918a47bd2af7b799fe`
- 当前 `main` 上 `PACK_MANIFEST.json` SHA-256：**`094d8c0dd087755330fcdfbbadb72628953455066244af53917e9c60aded20a3`**（`identity_sha256 = e4a16c620adf4e9d93c28241ad829b0d8538d093ac65f71d790a1f581ed8713f`）
- 整合席复核：Kimi 跨模型离线技术复核已完成（PR #1 评论 `8299611065`）；正式 `independent_review_seat` 签认、正式执行席、免费额度三项回执仍待 `user_gate` 确认。`formal_rerun_executed=false`、`independently_replicated=false`
- PR #2：因 draft 状态与 API 限制未以 merge 关闭（仍 open/draft），但其 `LEGACY_PROVENANCE_20270101.md` 已逐字节原样写入研究仓 `main`（blob `c195dad3…`，落盘提交 `d8eca4766a72ef468d7855520fcd2dc821ccb1d2`），并已在 PR #2 评论说明，可由用户手动关闭
- VMOL-L1 来源更正：`main` 的 `REPRODUCTION_KIMI_20270102.md` 第 4 节与 `README.md` 已更正：legacy CSV 第 49 行系 Kimi 转录损坏，原始 CSV（SHA-256 `ad550571…`）完好；旧 `0.7088623046875` 作废（正确口径：原始 16 行 `0.7134195963541666`、15 完整行 `0.7118489583333334`、复算 `0.717041015625`）
- L0→L2 复算与 T2-J 独立，不解冻 L3；`L3-DIAG-001` 保持 `blocked_pending_t2`
- 正式独立执行窗口：2027-01-04 至 2027-01-10 UTC（三项前置回执齐备后才可执行）
- 当前正式模型调用与付费：0

## 交接内容

- `agent_tasks.json`：任务、席位、范围、预算、终点、禁止事项与交付物（哈希已锁定，暂勿修改）。
- `T2J_CODEX_PROMPT.md`：Codex 执行合同。
- `orchestrator.py` / `test_orchestrator.py`：注册表校验与 6 项测试。
- `KIMI_QA_UPDATE_20270101.md`、`KIMI_INPUT_AUDIT_PREP_20270101.md`：早期 v3 预检与审计准备记录。
- `KIMI_VMOL_L2_REPRO_20270102.md`：L2 全量复算证据。
- `KIMI_VMOL_L0_L1_REPRO_20270102.md`：L0/L1 复算记录（其中 legacy CSV 口径已被后续复核更正）。
- `KIMI_PR1_PR2_REVIEW_20270102.md`：合并前复核快照（含哈希核验、反例与三项前置回执详情）。
- **`KIMI_PR_MERGE_SYNC_20270102.md`：最新合并后同步（merge 提交、main 落盘哈希、PR #2 真实状态与窗口前待办）。**

## 给 Codex 与执行席的边界

1. 研究仓 `main` 上 `docs/t2_rerun_pack/` 的 21 个清单锁定文件与 `orchestration/agent_tasks.json` 已被预检哈希 pin 锁定，**请勿直接改动**（改动会导致 `--verify-manifest` 失败）；后续硬化若必要须走新分支 PR 并同步更新清单与 pin。
2. 正式执行前必须补齐：正式独立复核签认、独立非 audit 执行席与唯一受管声明目录、Kimi/MiniMax 免费额度确认。
3. 全局只签发一个 `budget_ref`，固定唯一绝对输出路径；程序本地 `.reserved` 不能跨声明目录或跨机器防重复。
4. 正式验收必须检查受管 `.manifest.json` 与 `identity_sha256 = e4a16c620adf4e9d93c28241ad829b0d8538d093ac65f71d790a1f581ed8713f`；拒绝 `n_selected=null` 的无清单摘要。
5. 遇 401/403/配额不足或需付费，停止对应通道并保留原始记录，不付费、不换凭据、不静默重试。
6. L3 继续保持 `blocked_pending_t2`；未获用户批准不外发、不清偿。
