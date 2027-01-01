# T2-J Codex 交接包

## 当前状态

- 任务：`T2-J-CODEX-001`
- 状态：`ready_for_codex`（待 Codex 执行，**不是已完成**）
- 注册表 SHA-256：`b97e0d55ae38850aa1521af456234862eb05ba8a2c9608269487586ba68ef77f`
- 当前 T2-J 执行基线：`verification-learning-papers@574f7bb33b754934974772b7feda1393ee331ca3`
- 预检版本：v3；新增重复冻结键拒绝、提供方失败日志和源码秘密模式扫描
- 输入准备：三份原始 JSONL 的 Git blob 与字节数已登记；真实输入审计器已加入
- 补充复算：L2 已于 `08f018088ad36be8a9f8afa3c0e4b941e667c198` 完成 16 种子、80 分支复算；L0→L1 已于 `6237acf83030cac31247a4d982bddbdffb91b875` 完成 112 分支复算并登记历史 CSV 异常
- 正式独立执行窗口：2027-01-04 所在周
- 当前网络调用：0

## 交接内容

- `agent_tasks.json`：任务、席位、范围、预算、终点、禁止事项与交付物。
- `T2J_CODEX_PROMPT.md`：Codex 执行合同，可直接执行。
- `orchestrator.py`：注册表校验与合同生成。
- `test_orchestrator.py`：6 项离线测试。
- `KIMI_QA_UPDATE_20270101.md`：整合席复验结果与 v3 基线变更说明。
- `KIMI_INPUT_AUDIT_PREP_20270101.md`：真实输入身份、审计命令与当前阻塞。
- `KIMI_VMOL_L2_REPRO_20270102.md`：L2 全量复算证据、入口修复和科学边界。
- `KIMI_VMOL_L0_L1_REPRO_20270102.md`：L0/L1 复算、历史 CSV 异常及证据使用规则。

## 给 Codex 的实施边界

1. 只修改 `docs/t2_rerun_pack/`；
2. 不改主要终点、历史结果、凭据、端点或模型；
3. 正式执行必须给出正数 `--max-records`；
4. 输入、提示词、代码或模型身份变化即拒绝续跑；
5. 分析只使用最新 attempt，不重复计数；
6. 凭据只从环境变量读取，禁止进入源码、日志和 manifest；
7. 先完成离线检查，不提前声称正式重放完成；
8. 从上述基线开始，不把整合席 QA 报告当作 Codex 执行回执；
9. 先在仓库根目录运行 `python3 docs/t2_rerun_pack/audit_frozen_inputs.py --repo-root .`，保留生成的 `FROZEN_INPUT_AUDIT.json`，再复跑 v3 预检；
10. L0—L2 复算不替代 T2-J，也不解冻 L3；L1 旧 CSV 必须带 `legacy` 标记引用。

## 需要返回给 Kimi 整合席

- 提交或分支哈希；
- 测试日志；
- 输入、代码、模型哈希；
- 真实输入审计报告及失败记录；
- 阻塞与未完成项；
- 负结果；
- 下一项最小任务建议。

独立复核由另一模型族或云机执行；Codex 的实现不自动等于独立复算通过。
