# Codex 执行合同：T2-J 判官原始输入独立重放环境硬化与执行准备

任务 ID：`T2-J-CODEX-001`
状态：`ready_for_codex`
注册表哈希：`b97e0d55ae38850aa1521af456234862eb05ba8a2c9608269487586ba68ef77f`

## 目标

Make the existing T2-J replay package independently executable with explicit budgets, frozen identities, deterministic latest-attempt analysis and complete evidence manifests.

## 允许修改的路径

- `docs/t2_rerun_pack/`

不得修改其他文件；如需扩大范围，先停止并提交变更请求，不得自行扩大。

## 输入与身份

- `data/raw_judge_experiment/output_real/scores_raw.jsonl` — SHA-256 must be recorded before execution
- `data/raw_judge_experiment/output_hard/scores_raw_hard.jsonl` — SHA-256 must be recorded before execution
- `data/raw_judge_experiment/output_magnitude/scores_raw_mag.jsonl` — SHA-256 must be recorded before execution
- `docs/t2_rerun_pack/replay_judge_inputs.py` — current reviewed baseline; all changes must produce a new code hash

## 预算与资源

```json
{
  "network_calls_now": 0,
  "formal_window": "2027-01-04 week; only after independent executor and budget are confirmed",
  "max_records": 2600,
  "max_workers": 2,
  "paid_resource": false
}
```

## 依赖

- None.

## 禁止事项

- paid_api_call
- credential_or_endpoint_change
- primary_endpoint_change
- frozen_input_change
- history_rewrite
- external_post
- threshold_retune_for_appearance
- secret_in_source_or_log

## 必须通过的检查

- [ ] offline_preflight_without_credentials
- [ ] execute_requires_positive_max_records
- [ ] resume_refuses_changed_input_prompt_code_or_model
- [ ] completed_resume_without_network
- [ ] latest_attempt_deduplication
- [ ] legacy_and_strict_parser_separation
- [ ] threshold_5_6_7_and_per_seed_wilson
- [ ] manifest_hashes_and_failure_logging

## 主要终点

- per-judge and per-type pass rates with counts and Wilson intervals
- per-seed results and threshold 5/6/7 sensitivity
- latest-attempt deduplication correctness
- exact resource and identity manifests

## 必须交付

- `docs/t2_rerun_pack/replay_judge_inputs.py`
- `docs/t2_rerun_pack/analyze_replay.py`
- `docs/t2_rerun_pack/preflight.py`
- `docs/t2_rerun_pack/preflight_results.json`
- `docs/t2_rerun_pack/PACK_MANIFEST.json`
- `docs/t2_rerun_pack/CODEX_EXECUTION_REPORT.md`

## 完成判定

- All required offline tests pass without network calls
- No secrets are present in source, logs, manifests, or reports
- No formal replay is claimed before the independent execution window
- An independent reviewer can reproduce the offline checks from the manifest

## 失败处理

- record blocked with exact reason
- do not silently retry
- do not change endpoints, thresholds, credentials or primary endpoints
- preserve failed outputs and manifests

## 返回给整合席

- branch_or_commit_hash
- test_log
- input_code_model_hashes
- remaining_blockers
- negative_or_unfinished_items
- suggested_next_minimal_task

## 硬约束

- 不将 `implemented` 写成 `independently_replicated`；
- 不把预检、负结果或未执行项包装成成功；
- 不发布、不投稿、不清偿、不改凭据、不付费；
- 结果无论正负都保留原始日志；
- 本合同不授予对外表达权。
