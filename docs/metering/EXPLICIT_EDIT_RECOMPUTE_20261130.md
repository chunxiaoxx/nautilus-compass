# Explicit Edit 已发布结果独立复算记录 (2026-11-30)

对应 `docs/RESTART_HANDOFF_20261127.md` G3:先冻结公开数据集版本、评分脚本、输入、输出字段和复算命令,只做已发布结果重算,不启动新模型,不做 CI 集成。

外部触发:`alexshpunt/explicit-edit-benchmark#212`。维护者回帖(2026-11-25 后,账号 alexshpunt-clanker)要求:选一条已发布的 Explicit Edit 1.0 结果,pinned HF Dataset revision,用其公开评分方法复算;回帖需给出 proposed inputs、reproduction steps、public card 会显示什么;card 必须标明 benchmark version 与 Dataset revision,并区分"从已发布数据重算分数"与"重跑基准";初步阶段只用公开数据,不接 CI,不跑新模型。

## 一、结论

复算做成:用维护者已发布的逐任务原始观测(trials/rounds 分片),按其已发布评分公式独立重算,19 个已发布字段全部逐项精确复现,零差异;5 个数据分片 SHA-256 与发布值全部一致。全程未运行任何模型、未调用付费接口。

## 二、复算对象与边界

- 基准:Explicit Edit(explicit-edit/explicit-edit,version 1,contract explicit-edit-v1),226 个确定性字节级文件编辑任务。
- 选中结果:run `official-36778089853-1`,即 leaderboard.json 第 19 行(下标 18,共 214 行)。选它的理由:维护者官方 workflow 产物(purpose=official,verification=verified)、单 profile 单配置、全量 226 任务、first ≠ final(有 1 个任务先失败后经 Oracle 恢复),公式两项都非平凡。
- 复算边界:复算的是"已发布逐任务布尔结果 → 已发布聚合分"这一段算术。逐任务的 firstExactPassed/finalExactPassed 是发布数据,不是我们重测的;字节级比对发生在他们运行时,原始模型输出文件树不在公开数据里,无法离线重验(见第六节)。

## 三、冻结的输入

| 名称 | 坐标 | 哈希(SHA-256) |
| --- | --- | --- |
| HF Dataset 仓库 | `alexshpunt/explicit-edit-benchmark`,pinned revision `d3be37263882637bde20ec43495c532336bf6456`(2026-11-16T14:51:38Z) | (revision 本身) |
| run 索引 | `dataset-index.json` @ 上述 revision,2,882,959 B | `cc57ec0e075854847a9c55d36e3e2cbac78f78f0fb70e0691cda125e0d5e35f2` |
| 已发布榜单 | `leaderboard.json` @ 上述 revision,597,507 B | `9481c02bddc2ca6f6d886c026a99e136793ce56fcf847dc6e35b4bbb40986855` |
| 汇总统计 | `summary.json` @ 上述 revision,201,716 B | `47d5ad60d9007359a22906e1afec7ba45127af9609893a863da94a0bedfafddf` |
| 评分方法文档 | GitHub `docs/methodology.md` @ commit `6d2769d2fbb547627b6f232541ff82ddfe81680c`(main HEAD,读取时点) | `2161128c2a9e90fc259da6a25c8ff503193e72bdf740dc8b693b2b11c64200c8` |
| 评分脚本 | GitHub `scripts/result-aggregation.mjs` @ 同 commit;最后实质改动 commit `6f6e0bd2c9f533d2f9ab7ecfad6342b02f34bd2d`(2026-09-18) | `3a49f92aac590d7653129368c62719386ff1c6ce5e675adfba3ce11d59b6b1bc` |
| 分片 profiles | `data/profiles/official-36778089853-1.jsonl.gz`,307 B | `755174be62a9531a57554ec0c2c593ceaf7bc8a80a93323da6c2bf9e7f046783`(与 dataset-index 发布值一致) |
| 分片 configurations | `data/configurations/official-36778089853-1.jsonl.gz`,340 B | `bfd9a9e430d99c7a2638adb0c543964eaf112077e9604c7a9a6e1ccead84c1cd`(同上) |
| 分片 trials | `data/trials/official-36778089853-1.jsonl.gz`,11,531 B | `26c15b0dc6068ddbc2d1436526d6a2a9e0cbf7b6efcd30bf3269482e7d03eaec`(同上) |
| 分片 rounds | `data/rounds/official-36778089853-1.jsonl.gz`,10,446 B | `2af924908ea81d333a80ef8e8293da8112c6015a8dd4c9302a253d6c4bab7563`(同上) |
| 分片 tool-calls | `data/tool-calls/official-36778089853-1.jsonl.gz`,5,143 B | `2c49fe0a712686dc94d0a6bc631b74512e37f8d743ed34fc641f4d74505eb24a`(同上) |
| 任务集哈希 | run.taskSetSha256 = benchmark.hash | `80f793e69c53a8e768165d8460daec9d714b86da9989c6d4e1cf3c8f79d8ef69` |
| 验证器哈希 | run.verifierSha256 | `8bd4be15c886bba84e8a6fa46576c43f2ca0f02d2536d98403f97361914a166d` |
| 配置哈希 | profile.configurationHash = harness sourceHash | `ae81e593e93ec84f4e6905b9aaf4df34557d97618ac6dd5ad212a0b792b1f529` |
| 官方证明 | submissionId `1f5f0210cc96ea023fb81e24e0a08d7c0522ff0358a5368eef5bb06e5a7dc620`;executionId `e55e5efef9b0cac38a8591dc511cc8c3fd223d5d91dc5152f4fd841c889873ca`;artifactSha256 `79bdf18c9dc33c4f02d994d247c9081919e98987f9d16e333efbb5d54077c035`;workflow `alexshpunt/explicit-edit-benchmark-run` run 36778089853 attempt 1;acceptedCandidateCommit `742f91202939aebb58cc2a4ac93ccbc88a2eb25f` | (原样登记,未做密码学验证) |

评分公式(已发布,leaderboard.json `scoring` 字段):id `explicit-edit-score`,version 2,formula `coverage * (0.75 * taskBalancedFirstExactRate + 0.25 * taskBalancedFinalExactRate)`,source `scripts/result-aggregation.mjs`;exclusions 决策为空(`decisions: [], applied: []`),无需应用排除。

配置身份(发布行与 profile 分片一致):model deepseek-v4-pro / provider deepseek / harness baseline-agent 0.99.1 / agent pi 0.99.1 / thinking low / policy oracleRecoveries=5, retryFailures=0, timeoutMs=120000, concurrency=10。

输出字段清单(复算产出并参与比对的 19 项):firstExactRate, finalExactRate, recoveryGain, qualityScore, coverage, score, observations, taskCount, benchmarkTaskCount, recoveryRounds, providerFailureTrials, providerFailureRate, complete, duration.total, duration.observations, cost.total, cost.observations, tokens.total, tokens.observations。

## 四、执行的命令(可原样重跑)

数据目录:`C:\Users\chunx\.claude\jobs\b7d124a9\tmp\explicit_edit\`;脚本目录(与数据分离):`C:\Users\chunx\.claude\jobs\b7d124a9\tmp\explicit_edit_work\`。总下载量约 3.7 MB,单文件最大 2.9 MB,远低于限额。

```sh
REV=d3be37263882637bde20ec43495c532336bf6456
RUN=official-36778089853-1
BASE=https://huggingface.co/datasets/alexshpunt/explicit-edit-benchmark/resolve/$REV
curl -sL "$BASE/dataset-index.json" -o ds/dataset-index.json
curl -sL "$BASE/leaderboard.json"   -o ds/leaderboard.json
curl -sL "$BASE/summary.json"       -o ds/summary.json
for f in profiles configurations trials rounds tool-calls; do
  curl -sL "$BASE/data/$f/$RUN.jsonl.gz" -o "ds/run/$f.jsonl.gz"
done

# 复算(stdlib-only,无网络,无模型)。脚本已入库:ops/recompute_explicit_edit.py
python -I ops/recompute_explicit_edit.py <数据目录> <输出json路径>
# 数据目录 = 上面下载到的目录(内含 ds/ 与 ds/run/);输出 JSON 含复算字段与逐项比对
```

复算脚本 SHA-256:`a788bb2be5817637abe9ab99778775def945aed96922abc47cb41e99859aba3d`(纯 stdlib,实现第三节公式;不执行仓库自带脚本)。脚本已入库为 `ops/recompute_explicit_edit.py`。2026-11-30 主会话独立复核:重跑脚本输出一致;另只读 trials 分片做了一遍最简复算(225/226、1.0、得分 0.9966814159292036),并与 `leaderboard.json` 第 19 行的公布值逐项核对一致。

脚本做的事:逐行读 trials,按任务聚合 first/final 通过数;任务级比率取均值(任务均衡);quality=0.75×first+0.25×final;coverage=观测任务数/声明任务数(226);score=quality×coverage;效率字段(duration/cost/tokens)按 rounds 分片按 trial 汇总;并做 trials↔rounds 内部一致性核对与分片哈希核对。

## 五、结果对比(公布值 对 复算值)

| 字段 | 公布值(leaderboard.json 行 18) | 复算值 | 一致 |
| --- | --- | --- | --- |
| firstExactRate | 0.995575221238938 (=225/226) | 0.995575221238938 | 是 |
| finalExactRate | 1 | 1.0 | 是 |
| recoveryGain | 0.004424778761061954 | 0.004424778761061954 | 是 |
| qualityScore | 0.9966814159292036 | 0.9966814159292036 | 是 |
| coverage | 1 | 1.0 | 是 |
| score(保守榜分) | 0.9966814159292036 | 0.9966814159292036 | 是 |
| observations | 226 | 226 | 是 |
| taskCount | 226 | 226 | 是 |
| benchmarkTaskCount | 226 | 226 | 是 |
| recoveryRounds | 1 | 1 | 是 |
| providerFailureTrials | 0 | 0 | 是 |
| providerFailureRate | 0 | 0.0 | 是 |
| complete | true | true | 是 |
| duration.total(秒) | 3040.077479347999 | 3040.077479347999 | 是 |
| duration.observations | 226 | 226 | 是 |
| cost.total(美元) | 1.876828712 | 1.876828712 | 是 |
| cost.observations | 226 | 226 | 是 |
| tokens.total | 3659807 | 3659807.0 | 是 |
| tokens.observations | 226 | 226 | 是 |

哈希核对:5/5 分片与 dataset-index 发布值一致。内部一致性核对(trials 对 rounds 两个独立发布分片互证):226 trial 的 rounds 数与 rounds 分片行数全部相符;firstExactPassed 与该 trial 第 0 轮 exactPassed 全部相符;finalExactPassed 与"任一轮 exactPassed"全部相符;226 个声明任务恰好各观测 1 次,无越集、无缺漏、无重复 trial id。

失败任务明细(唯一一个先失败的任务):`insert-block-100-unicode`,第 0 轮 difference=unknown,第 1 轮 pass,经 1 次 Oracle 恢复转成功;与 run.completeness.unknownDifferences=1 相符。

## 六、差异与可能原因

零差异。浮点值逐位相同(同为 IEEE754 double,均值与加权次序同构);整数与布尔全等。没有任何需要归因的不一致。

## 七、证据分层

- [实测] 上述全部:issue/仓库/数据集读取,分片下载与哈希核对,复算运行,19 字段逐项比对,一致性核对。
- [推断] 逐任务布尔结果由其验证器在运行时产生——依据其 docs(official-community-runs.md 的信任边界)与 verified 标记,非本次独立重测;官方证明链(artifactSha256/signerSha/acceptedCandidateCommit)按发布值登记,本次未做密码学验证(其 artifact 未下载)。
- [不可验] (a) 对原始模型输出重跑字节级验证:原始文件树不在公开数据集,只有结果布尔与轮次元数据;(b) fixtureSha256 与仓库任务生成器的对应:需运行仓库 `npm run bench:list`,按约束本次不执行仓库代码;(c) 其余 213 行已发布结果本次未复算(方法同构,可批量,见下)。

## 八、下一步与需要用户拍板的事

1. 已回帖交付(2026-11-30,评论 7268378696;经用户当日授权)。回帖含维护者要的三件:Proposed inputs、Reproduction steps、Results,另加一句范围说明,并附本记录与脚本的仓库链接。原拟文留档如下:
   Proposed inputs: pinned Dataset revision `d3be3726…`, run `official-36778089853-1`, shards profiles/configurations/trials/rounds/tool-calls(SHA-256 与 dataset-index 内发布值一致);scoring method `docs/methodology.md` scoring v2, `scripts/result-aggregation.mjs` @ `6d2769d2…`。
   Reproduction steps: 下载上述 5 分片 + leaderboard.json,本地纯 stdlib 脚本按任务均衡均值重算 quality=0.75×first+0.25×final、score=quality×coverage;19 字段全部逐位复现。
   Public card 会显示:benchmark `explicit-edit/explicit-edit` v1(contract explicit-edit-v1)、Dataset revision `d3be3726…`、run/submission id、verifier/taskSet/configuration SHA-256、"recomputed from published data(未重跑基准)"的明示标注、公布值对复算值逐项对照表、零差异结论。
2. 复算脚本已入库为 `ops/recompute_explicit_edit.py`(2026-11-30),记录不再依赖临时目录,他人可原样重跑。
3. 是否扩展到其余 213 行(同方法纯算术,无模型;可批量复算后给出全榜对照表)。维护者只要求"一条结果",扩展与否由用户拍板。
4. 未做(超本次范围):views.json(33 MB)与 aggregate-state.json(49.5 MB)的 Explorer 层复算;官方 artifact 密码学验证;CI 集成(维护者明确此阶段不做)。

## 附:过程约束执行情况

未运行任何模型/LLM 评审,未调用付费 API,未发 GitHub 评论或邮件,未 git 提交;下载 3.7 MB(限额 2 GB,单文件最大 dataset-index.json 2.9 MB,限额 500 MB);下载数据放 `C:\Users\chunx\.claude\jobs\b7d124a9\tmp\explicit_edit\`,脚本放同级 `explicit_edit_work\`,读数据的 Python 一律 `-I`;未执行仓库自带安装脚本,未 pip install;未改代理;未打印令牌。
