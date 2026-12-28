# A2A #198 写路径邀请：内部裁定与回帖草稿
**Write-path invitation: internal ruling + reply draft — 2026-12-27**

- 背景：对方（alanwang100）2026-12-15 在 issue #198 邀请把试点扩到写路径（`settlement.transfer` / `metering.record` / `audit.record`）或建双向核验，并期待刷新版 NAU 逐能力对比表。我方 12/23 第二周汇总帖已注明"内部评审后再答、本帖不构成承诺"。
- 本文件性质：内部裁定记录 + 待授权回帖草稿。**回帖属外部动作，未经用户明确授权不发布**（外发硬闸）。
- 裁定依据：用户 2026-12-27 会话指令"都要处理，继续推进"（含"裁定写路径邀请"一项）。

## 一、内部裁定（已生效）

1. **接受，但分两步**：第一阶段只接 `metering.record` 与 `audit.record` 两个证据/计量类写工具（写操作的结果本身可被独立复算，风险可控）；`settlement.transfer`（价值转移）缓一步，列为第二阶段候选，启动前提见下。
2. **第二阶段前提（transfer）**：对方提供网关版本/发布坐标（试点包登记缺口 E10，至今未补）；写路径 fixtures 与生产隔离的说明；双花/幂等测试的联合方案。
3. **双向核验**：方向同意，但我方侧就绪度不足（NAU 生产路径三个缺口：哈希链转账账本、统一跨端点幂等键、转账 ID——试点包 §6.5 如实登记）。口径：先做 NAU 能力对比表的**代码刷新版**（代码列仍为 11/22 读数，需重读平台代码），刷新后如实给出；双向核验排期在刷新之后。
4. **纪律延续**：签名回执格式、证据落盘、审计席验签、失败如实上报，全部沿用只读试点建制；写路径每次写操作纳入回执的签名字段。
5. **失败处理**：写路径出现不可复算或不可验，先区分外部扰动与协议回归（沿用试点包风险条 4），FAIL 如实上报，不掩码。

## 二、回帖草稿（英文，待用户授权后发布）

> Thanks for the patience — the two-week read-only pilot is now closed (14/14 runs PASS, zero writes, fixture ledger unchanged, 7 signed receipts independently verifiable in our repo under `docs/evidence/a2a_pilot/`).
>
> On extending to the write path: we'd like to accept in two stages.
>
> **Stage 1 (proposed start): `metering.record` and `audit.record`.** These are evidence-type writes whose outcomes are themselves independently recomputable, so the same verification discipline applies: every write enters the signed receipt as a covered field, and any write we cannot recompute or re-verify is reported as FAIL, unmasked. Same daily cadence, same ed25519 receipts, evidence bundles in our public repo.
>
> **Stage 2 (candidate): `settlement.transfer`.** Before touching value-moving writes we'd need three things from your side: (1) a gateway version or release coordinate — during the read-only pilot the digest protocol was our only anchor, and for write-path semantics that is not enough; (2) confirmation that write fixtures are isolated from anything production-facing; (3) a joint plan for idempotency / double-spend test cases on fixture accounts.
>
> On mutual verification: agreed in direction, with honest sequencing. Our side (NAU) has three documented production-path gaps (hash-chain transfer ledger, unified cross-endpoint idempotency keys, transfer IDs). Before proposing any mutual-verification schedule we will refresh the capability comparison table — the code column is still a 2026-11-22 reading and needs a re-read of the current platform code. We'd rather hand you a refreshed, honest table than a stale one.
>
> If Stage 1 scope works for you, please confirm: fixture accounts for metering/audit writes, and whether the canonical serialization for these two tools matches the settlement ledger format or has its own spec.

## 三、后续动作（回帖发出后）

| # | 动作 | 责任 | 触发 |
|---|---|---|---|
| 1 | 起草 Stage 1 写路径验收字段表（沿用试点包第四节格式） | audit seat | 对方确认范围后 |
| 2 | NAU 对比表代码列刷新（重读平台代码） | 工程线 | 回帖发出即启动 |
| 3 | 试点包文首加进展行（裁定日期+回帖评论号） | audit seat | 回帖发出后 |
| 4 | transfer 阶段二评估 | 用户裁定 | 对方提供版本坐标后 |

## 四、纪律附注

- 回帖中所有数字（14/14、7 份回执、零写）与试点包记录一致，可核。
- 三个 NAU 缺口为自报，回帖中如实保留——对称性条款（试点包 §6.5）要求叙事前先明示不对称。
- 若用户修改回帖文字，修改版替代本草稿，本文件保留为裁定记录不删。
