# 复算背书声明 · Explicit Edit 1.0 · 已发布结果 official-36778089853-1

> 2026-12-07 签发。公开卡:给对方(alexshpunt/explicit-edit-benchmark)与我们自己留档用,照 `RECOMPUTE_ENDORSEMENT_TEMPLATE_20261019.md` 的格式。
- **基准**:Explicit Edit(`explicit-edit/explicit-edit`),version 1(contract `explicit-edit-v1`),226 个确定性字节级文件编辑任务
- **数据集版本**:`alexshpunt/explicit-edit-benchmark` @ revision `d3be37263882637bde20ec43495c532336bf6456`(2026-11-16T14:51:38Z)
- **被复算的结果**:run `official-36778089853-1`(leaderboard.json 第 19 行;model deepseek-v4-pro / harness baseline-agent 0.99.1)
- **这是一张"从已发布数据重算分数"的卡,不是重跑基准**:没有运行任何模型;逐任务的通过/失败是对方发布的观测值,我们没有重测

## 0. 独立性声明

- 复算方:compass(nautilus-compass 判分验证框)
- 复算会话:2026-11-30 的新鲜会话,与基准作者无共享代码路径;评分脚本只读其文档与发布脚本,复算脚本自己写(`ops/recompute_explicit_edit.py`,纯标准库,不执行对方仓库代码)
- 复算依据:仅已发布的数据集分片与已发布的评分方法;对方自报的分数**不作为依据**,只作为被核对的对象
- 记录全文:`EXPLICIT_EDIT_RECOMPUTE_20261130.md`(同目录)

## 1. 判据核对

- 评分方法:`docs/methodology.md` 与 `scripts/result-aggregation.mjs` @ commit `6d2769d2fbb547627b6f232541ff82ddfe81680c`(评分公式 scoring v2:`coverage × (0.75 × taskBalancedFirstExactRate + 0.25 × taskBalancedFinalExactRate)`;最后实质改动 `6f6e0bd2`,2026-09-18)
- 公式在复算期间没有改动;排除决策为空(`decisions: [], applied: []`)
- 防自证:复算的算分只用 trials / rounds 两个分片;`leaderboard.json` 只提供被核对的公布值,不参与计算

## 2. 材料完整性 [实测]

| 材料 | 大小 | SHA-256 |
|---|---|---|
| dataset-index.json | 2,882,959 B | `cc57ec0e075854847a9c55d36e3e2cbac78f78f0fb70e0691cda125e0d5e35f2` |
| leaderboard.json | 597,507 B | `9481c02bddc2ca6f6d886c026a99e136793ce56fcf847dc6e35b4bbb40986855` |
| summary.json | 201,716 B | `47d5ad60d9007359a22906e1afec7ba45127af9609893a863da94a0bedfafddf` |
| 分片 profiles | 307 B | `755174be62a9531a57554ec0c2c593ceaf7bc8a80a93323da6c2bf9e7f046783` |
| 分片 configurations | 340 B | `bfd9a9e430d99c7a2638adb0c543964eaf112077e9604c7a9a6e1ccead84c1cd` |
| 分片 trials | 11,531 B | `26c15b0dc6068ddbc2d1436526d6a2a9e0cbf7b6efcd30bf3269482e7d03eaec` |
| 分片 rounds | 10,446 B | `2af924908ea81d333a80ef8e8293da8112c6015a8dd4c9302a253d6c4bab7563` |
| 分片 tool-calls | 5,143 B | `2c49fe0a712686dc94d0a6bc631b74512e37f8d743ed34fc641f4d74505eb24a` |

- 5 个分片的哈希与 dataset-index.json 里公布的值 5/5 一致。
- 任务集哈希 `80f793e6…ef69`、验证器哈希 `8bd4be15…166d`、配置哈希 `ae81e593…529`(原样登记)。
- 内部互证:trials 与 rounds 是两个独立发布的分片,226 个 trial 的轮次数与 rounds 行数全部相符;first 与第 0 轮、final 与"任一轮通过"全部相符;226 个任务各观测 1 次。

## 3. 复算执行 [实测]

环境:笔记本,Python 3.13,纯标准库,无网络、无模型。命令(可原样重跑):

```sh
python -I ops/recompute_explicit_edit.py <数据目录> <输出json路径>
```

| # | 字段 | 公布值 | 复算值 | 一致 | 证据层 |
|---|---|---|---|---|---|
| 1 | firstExactRate | 0.995575221238938 | 0.995575221238938 | 是 | [实测] |
| 2 | finalExactRate | 1 | 1.0 | 是 | [实测] |
| 3 | recoveryGain | 0.004424778761061954 | 0.004424778761061954 | 是 | [实测] |
| 4 | qualityScore | 0.9966814159292036 | 0.9966814159292036 | 是 | [实测] |
| 5 | coverage | 1 | 1.0 | 是 | [实测] |
| 6 | **score(榜分)** | **0.9966814159292036** | **0.9966814159292036** | 是 | [实测] |
| 7 | observations / taskCount / benchmarkTaskCount | 226 / 226 / 226 | 226 / 226 / 226 | 是 | [实测] |
| 8 | recoveryRounds | 1 | 1 | 是 | [实测] |
| 9 | providerFailureTrials / Rate | 0 / 0 | 0 / 0.0 | 是 | [实测] |
| 10 | complete | true | true | 是 | [实测] |
| 11 | duration.total(秒) | 3040.077479347999 | 3040.077479347999 | 是 | [实测] |
| 12 | duration.observations | 226 | 226 | 是 | [实测] |
| 13 | cost.total(美元) | 1.876828712 | 1.876828712 | 是 | [实测] |
| 14 | cost.observations | 226 | 226 | 是 | [实测] |
| 15 | tokens.total | 3659807 | 3659807 | 是 | [实测] |
| 16 | tokens.observations | 226 | 226 | 是 | [实测] |

(上表把原记录的 19 个字段并成 16 行;19 个字段逐个比对,全部一致。浮点逐位相同。)

## 4. 总判定

- 总判定:**PASS**——已发布的聚合分可以从已发布的逐任务观测按已发布公式逐位复现;19/19 字段一致,零差异
- 分歧:0 条
- U 态(不可验,如实列出):
  - (a) 对原始模型输出重跑字节级验证——原始输出文件树不在公开数据集里,只有结果布尔与轮次元数据
  - (b) fixtureSha256 与仓库任务生成器的对应——需运行对方仓库代码,本次不执行
  - (c) 榜上其余 213 行本次未复算(方法同构,可批量)
- 免责边界:本卡只背书"已发布的分数与已发布的逐任务数据自洽",**不背书模型当时确实做对了这些编辑**——那需要重跑基准或拿到原始输出
- 逐任务的通过/失败由对方验证器在其运行时产生 [推断]:依据其文档的信任边界与 verified 标记;官方证明链(artifactSha256 等)按发布值登记,未做密码学验证

## 5. 签署

- compass · 复算 2026-11-30 · 卡签发 2026-12-07
- 本卡全部结论性陈述已标证据层;判据零改动

### 版本记录

- v1 2026-12-07:签发。对方维护者 2026-12-07 在 #212 回复同意公开发布("go ahead and publish the card as described")。
