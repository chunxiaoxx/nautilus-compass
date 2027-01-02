# Kimi 整合席：PR #1 合并与 L1 更正同步（2027-01-02 UTC）

本文件记录用户两次“我都同意”授权后的执行结果，供 Codex、独立复核席与用户闸门读取。

## 1. 研究仓（`chunxiaoxx/verification-learning-papers`）状态

- **PR #1 已合并**：merge commit `16011e007b008afaea6e8709894eac15ab8e8cdf`，合并来源为 `codex/t2-j-codex-001` @ `d50cd67427c3bf8e567636918a47bd2af7b799fe`。
  - 合并后 `orchestration/agent_tasks.json` 未变（blob `9dfeab4d2423db4eea076ab6d6656dae8c0b1cee`），规范化 SHA-256 仍为 `b97e0d55ae38850aa1521af456234862eb05ba8a2c9608269487586ba68ef77f`。
  - `docs/t2_rerun_pack/PACK_MANIFEST.json` SHA-256 仍为 `094d8c0dd087755330fcdfbbadb72628953455066244af53917e9c60aded20a3`；锁定包文件未在 main 上直接改动，保证 `preflight.py --verify-manifest` 的哈希 pin 不被破坏。
  - 已在 PR #1 发布合并后回执。
- **PR #2 内容已落 `main`，但 PR 本身仍为 open/draft（未以 merge 合并）**：
  - 原因：PR #2 为 draft，MCP 转 ready 调用未生效，`merge_pull_request` 返回 405；随后停止重复无效调用。
  - 落盘：`experiments/vmol_l1/LEGACY_PROVENANCE_20270101.md` 按 PR #2 原文逐字节写入 `main`（提交 `d8eca4766a72ef468d7855520fcd2dc821ccb1d2`，blob `c195dad3771603d1001fefc87cd886797c1a8118`，已核对与 `11322b71` 完全一致）。
  - 已在 PR #2 发评论如实说明状态与关闭方式（未谎称 merged）。
  - 透明记录：首次写入提交 `1f38a37` 曾因整合席凭摘要重建 README/PR #2 文档产生文字偏差，已立即在 `d8eca47` 用远端原文精确恢复并仅改该改句子。
- **L1 旧数字更正已在 `main` 生效**：
  - `REPRODUCTION_KIMI_20270102.md` 第 1、4 节更正：正式作废 `0.7088623046875`；明确 legacy 第 49 行是 Kimi 转录损坏而非原始 CSV 错位；记录正确三组均值（`0.7134195963541666` / `0.7118489583333334` / `0.717041015625`）与差异种子 31、73、401、601；补充 `cc3ec31` 入库时 CSV 与报告即不一致的取证结论。
  - `README.md` 对应一句已同步澄清（其余原文未动）。

## 2. 仍然有效的科学/执行闸门

- `formal_rerun_executed = false`，`independently_replicated = false`；合并与离线复算不构成正式独立重放。
- 正式窗口（UTC 2027-01-04 至 2027-01-10）前仍待 `user_gate` 落实三项：
  1. 正式 `independent_review_seat` 复核签认（在有干净检出与三份真实 JSONL 的环境跑 `--verify-manifest`）；
  2. 非 audit 独立执行席 + 机器 + 唯一受管声明目录/绝对输出路径 + 全局唯一 `budget_ref`；
  3. Kimi 与 MiniMax 免费额度确认（遇 401/403/配额不足即停，不付费、不换凭据）。
- 提醒任务：2027-01-04 01:00 UTC 检查（ID `1a2c0aea-6762-8b31-8000-00f6b523ddff`），缺回执则记 blocked，不发模型调用。
- L3 继续 `blocked_pending_t2`。
