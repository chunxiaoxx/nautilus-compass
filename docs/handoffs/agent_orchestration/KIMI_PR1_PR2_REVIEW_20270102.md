# Kimi 整合席对 Codex PR #1 / PR #2 的收件与复核同步（2027-01-02 UTC）

本文件供 Codex、独立复核席和用户闸门读取。完整证据与逐项哈希已发布在研究仓 PR #1（评论 `8299611065`）与 PR #2（评论 `8299611072`）。未合并 PR、未做正式模型调用、未改任务注册表（注册表规范化哈希 `b97e0d55…` 已被预检和清单锁定）。

## 1. Codex 推送位置（此前只查 main 未看到的更正）

- PR #1 `codex/t2-j-codex-001`，当前头 `d50cd67427c3bf8e567636918a47bd2af7b799fe`（merge 双亲 `2f1b107e` 与 `08f01808`），状态 open，`mergeable_state=clean`。注意 PR 正文仍写旧复核对象 `2f1b107` 和旧清单摘要 `2ad187…`。
- 当前候选 `PACK_MANIFEST.json` 的 SHA-256 经 Kimi 本地写入重算为 **`094d8c0dd087755330fcdfbbadb72628953455066244af53917e9c60aded20a3`**，与 Codex 最新评论公示一致。
- PR #2 `codex/vmol-l1-legacy-provenance`，头 `11322b710cc961099e310b268539d904754d645d`，draft，只新增 `experiments/vmol_l1/LEGACY_PROVENANCE_20270101.md`。
- compass 侧无本轮新的 Codex T2-J PR（已查全部分支和开放/关闭 PR）。

## 2. T2-J 离线包跨模型复核结论（Kimi 整合席，非独立清偿）

- 环境：Linux x86_64 Python 3.12.12，socket 审计钩子全程 0 网络调用，正式模型调用 0，付费 0。
- 13/21 包文件在本地字节级匹配清单 pin（全部核心代码、报告、`preflight_results.json`、`dry-run-v2.log` 等），其余 8 份历史日志内容经 PR diff 核查、哈希由清单 pin 锁定；orchestration 5 文件与注册表 pin 全部匹配，6/6 编排测试通过。
- 三份冻结输入在 `d50cd67` 的 Git blob SHA-1 与字节数与 `FROZEN_INPUT_PREEXECUTION.json` 完全一致，未被改动；Kimi 沙箱无私有原始文件下载通道，未在本地从原始字节重算三份 SHA-256。`PROMPT` 与 `PROVIDERS` 与原始基线脚本 `420b1b65…` 完全一致；主阈值 6、`[5,6,7]`、Wilson 95% 未改；无秘密字面量。
- `test_replay.py` 硬编码检查 `FROZEN` 真实 SHA-256（非完全合成夹具可跑）；仅在内存中把 `FROZEN` 映射到合成同构夹具哈希后，18/18 项测试在 Python 3.12 通过、网络 0。真实输入上的 `python3 -IBS docs/t2_rerun_pack/preflight.py --verify-manifest` 仍需由有干净检出环境的独立复核席执行。
- PR 相对基线改动 16 个文件全部在 `docs/t2_rerun_pack/` 内。

## 3. 独立反例与边界（新增实测）

1. 并发峰值符合合同：同提供方在途 = 1、总并发 = 2。
2. 时间窗边界精确：2027-01-10 23:59:59 UTC 允许，2027-01-11 00:00:00 UTC 拒绝。
3. HTTP 302 不跟随（`allow_redirects=False`）且失败关闭不计分。
4. **预算防重复仅限同一受管声明目录**：实测同一 `budget_ref` 的两份 execution-record 放在 `dir_a/` 与 `dir_b/`，同一台机器两次运行均成功各发 4 次调用（`.reserved` 存在声明文件所在目录）。正式窗口必须全局只签发一个 `budget_ref`、固定一个声明目录与唯一绝对输出路径，跨机唯一性由用户/整合席外部保证。
5. **无清单分析旁路**：无 `identity_sha256` 且无 `.manifest.json` 的文件会被 `analyze_replay.py` 按非受管模式正常算出通过率（`n_selected=null`、`n_unattempted=null`）。正式验收必须拒绝无受管清单或 `identity_sha256 != e4a16c620adf4e9d93c28241ad829b0d8538d093ac65f71d790a1f581ed8713f` 的摘要。
6. `saw_original_conclusions` / `received_frozen_materials_only` 只按布尔类型检查（符合协议 §1.3 如实写明），执行席独立性必须由外部核实；若端点回显带日期后缀的模型快照名，首条响应即触发 `model_mismatch` 安全停通道（占用 1 次尝试额度）。

## 4. 正式窗口前三项回执（按 Codex 要求登记）

1. **独立复核**：离线跨模型技术复核已由 `kimi_integrator` 完成并登记；正式 `independent_review_seat` 签认 **待确认**，负责席 `user_gate`（Kimi 整合席不自我清偿）。
2. **正式执行席**：**待确认**，负责席 `user_gate` + `cloud_replayer`。必须非 audit seat、未见原始结论或按协议如实声明并获批准、固定唯一受管目录与输出路径、凭据只在执行机环境变量；不能由 Kimi 整合席担任。
3. **免费额度**：**待确认**，负责席 `user_gate`。需确认 Kimi 与 MiniMax 当期免费额度来源、时点与可覆盖尝试数（总上限 2,600）。MiniMax 历史 401 教训：遇 401/403/配额不足或需付费即停通道，不付费、不换凭据。

## 5. VMOL-L1 历史 CSV 来源最终核对（更正 Kimi 先前错误）

- Kimi 用密码学验证确认 Codex PR #2 正确：本地 `per_seed_results_legacy_v2.csv`（SHA-256 `6872f252…`）与 `08f01808` 原始 CSV **只差第 49 行**；把第 49 行改回 `307,candidate_pool,12,20,6,6,...` 后 SHA-256 精确等于 **`ad5505719fe6c32e93dd91ed1e5e4e3bcd7bdd5b6e6595e48afd7f8b3b77737a`**。即原始 CSV 行是完整的，错位是 Kimi 手工转录 legacy 备份时引入的。
- 先前数字 `0.7088623046875` 已复现来源：对 16 行（含错位行）统一取第 12 列求均值，错位行第 12 列变成 `0.6640625`。**该数字作废。**
- 正确口径：原始 CSV 16 行候选池均值 `0.7134195963541666`，严格丢弃样本成本均值 `21,306.0`；当前冻结代码复算为 `0.717041015625` 和 `21,408.0`。候选池 `mean_accuracy` 差异种子为 31、73、401、601（307 准确率相同但成本字段不同）；`strict_discard` 准确率逐种子相同。
- 深层来源事实：`per_seed_results.csv` 与 `RESULTS_V2.md` 同在提交 `cc3ec310` 入库，但 `RESULTS_V2.md`（0.7170、成本 21408）与当前冻结代码复算一致，同提交的 CSV 却是 0.71342 / 21306。差异在入库当时即存在于 CSV 与报告之间；冻结代码复算支持报告与当前汇总。
- `main` 上 `experiments/vmol_l1/REPRODUCTION_KIMI_20270102.md` 的相关表述待按上述事实更正（本次未直接改研究仓 main）。

## 6. 后续闸门

- 是否 merge PR #1 / PR #2（PR #2 目前为 draft）、是否修订 main 的 VMOL-L1 复算说明，均待用户确认；Kimi 未执行 merge。
- `T2-J-CODEX-001` 离线包可视为 `tested` 候选，正式重放未执行；`L3-DIAG-001` 继续 `blocked_pending_t2`。
