# T2-J 真实冻结输入审计准备

日期：2027-01-01（UTC+8）

## 已核实的输入身份

研究仓库基线：`574f7bb33b754934974772b7feda1393ee331ca3`。

| 输入 | 字节数 | Git blob SHA-1 |
|---|---:|---|
| `output_real/scores_raw.jsonl` | 289636 | `4ade6bdf9e16989ffe0484e6dc4ca91d314f001b` |
| `output_hard/scores_raw_hard.jsonl` | 75181 | `051b61639789b70219150670bd88970e767fce3c` |
| `output_magnitude/scores_raw_mag.jsonl` | 117180 | `4bc3faaf7b0deabebb0cb9a96cedafb3e830ca22` |

完整机器可读身份位于研究仓库 `docs/t2_rerun_pack/FROZEN_INPUT_PREEXECUTION.json`。SHA-256 当前为 `null`，因为本整合席环境没有私有仓库下载授权；不得把 Git blob SHA-1 冒充 SHA-256。

## 新增审计器

`docs/t2_rerun_pack/audit_frozen_inputs.py` 会在仓库检出环境中：

1. 重新计算三份输入的 SHA-256、字节数和 Git blob 身份；
2. 检查必需字段、已知 judge、非空文本和跨文件冻结键唯一性；
3. 汇总 judge、judge×type 和 seed 记录数；
4. 使用真实输入执行零网络 dry-run，核对 dry-run 记录数且不生成正式重放输出；
5. 生成不含原始 statement 文本的 `FROZEN_INPUT_AUDIT.json`，失败时也保留报告。

合成数据双向测试已通过：合法输入为 PASS，注入重复冻结键后为 FAIL。最终清单为 7/7 哈希匹配，T2-J 预检和编排 6 项测试保持通过。

## Codex 执行命令

在 `verification-learning-papers` 仓库根目录运行：

```bash
python3 docs/t2_rerun_pack/audit_frozen_inputs.py --repo-root .
python3 docs/t2_rerun_pack/preflight.py
python3 -m unittest -v orchestration/test_orchestrator.py
```

注意：最后一项编排测试的默认工作目录若需与既有合同一致，应改在 `orchestration/` 目录运行 `python3 -m unittest -v test_orchestrator.py`。

## 边界

真实输入的 SHA-256、分布和 dry-run 结果尚未由本整合席取得，当前只完成身份登记与审计工具准备。网络调用为 0，正式重放未执行。本文件不是 Codex 回执、独立重跑或独立清偿；L3 继续冻结。
