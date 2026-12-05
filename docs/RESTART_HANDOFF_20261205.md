# Compass 交接 · 2026-12-05

接 11/27 那份交接(`RESTART_HANDOFF_20261127.md`):发展历程、G0–G5 路线与 11/28–12/1 的逐日进展在那边,这里不重复。这一份是 12/5 的现场读数和之后要做的事(当晚随进展更新到 21:30),新会话从这里开始:先读本份,再按 `AGENTS.md` 开工。读数除标 [推断]、[不可验] 的以外,都是 12/5 当场实测。

## 一、先知道这五件

1. **公网召回入口曾因 Mac mini 离线两天不应答,12/5 晚已加主备回落。** nginx 原先把 `compass.nautilus.social/mcp/` 转到 Mac mini(Tailscale 地址 `100.84.23.45:8097`),Mac 自 12/3 09:57 离线后入口跟着不通,nginx 日志里 12/4 起有 1,100 多次失败请求,多数来自 MCP 目录站的爬虫与存活探测。12/5 19:48 改成:优先 Mac,连不上就转到云端本机的 MCP 服务(背后是云端自己的 BGE)。Mac 关机状态下实测:外部 initialize 3 秒内回 401,带令牌能召回云端自己的记忆。**现状:**12/5 晚已把笔记本的记忆同步到云端(每小时自动续同步),回落期间能查到笔记本的记忆;Mac 的记忆要等 Mac 开机后同步。经过与读数见 `docs/incidents/CLOUD_ENTRANCE_MAC_SPOF_20261205.md`。
2. **Mac mini 关机。** 用户 12/5 确认;Tailscale 记录最后在线 12/3 09:57。受影响的还有:Mac 上的自动蒸馏与值守、令牌更换(平台函 242823,用户裁定等 Mac 恢复再换)、审计席的五项探针。
3. **审计席三天没有有效读数。** 12/3 全部探针够不着,12/4、12/5 没有出报告。原因是笔记本一直待机到 12/5 15:13,而计划任务原先"错过后不补跑""电池供电不启动"。三项设置 12/5 已改并回读确认。
4. **验真测试 12/5 晚已做完,照预先登记的判据通过。** 原样透传 3 次都判"身份一致",换小模型的 6 次都判"身份不符";另有 1 次因我方转发端截断判"无法判定",不算验真方的问题。10 份报告以我们的域名公开在对方站上,对方 19:37 已答复在安排下线。对方不接受临时隧道域名,路由临时改用自有域名,测完已撤。
5. **云端嵌入服务今天两次风暴。** 两段各十几分钟里条目缓存被逐出 17,432 次,嵌入时间两次被同一个项目占满,4 个客户端断开。和 R2 是同一类问题,量更大。
6. **(12/6 凌晨补)Code80 的 Claude 名字、GPT 名字与 grok-4.3 像是同一个后端配了人设;它的 Gemini 4 Argon 与 Grok 4.7 像真货。** 验真方把 Claude、GPT 的三个名字归到同一个别的型号;查了中转站(干净)并直连 Code80:多出来的提示是 Code80 加的,三个 Claude 名字的分词计数与 GPT 名字只差一个常数。随后补跑的 Gemini、Grok 四次验真全对:两次透传判一致(Gemini、Grok 4.7 各是另一套分词器),两次换小判不符。详见第九节、`docs/evidence/verify_lab_3v_20261206/relay_probes.md` 与 `docs/evidence/verify_lab_gg_20261206/`。A2A 的"与参考摘要比对"已在 12/7 前上线。

## 二、现场读数

### 仓库

- `main` 工作区干净。12/5 已推送,`origin/main` 与本地一致;比 12/1 多的是审计席 12/2、12/3、12/5 的三份体检和这一份交接。
- CI 最后一次运行(`c52d93e9`)全绿。PyPI 最新 3.3.2。GitHub 1138 星、33 个 fork,近 14 天 265 次浏览、约 70 个访客。
- 没有残留的工作树。

### 云端(`ssh cloud` 从笔记本直连可用)

- `compass`、`compass-mcp-http`、`compass-mcp-tcp`、`compass-judge-status`、`compass-bge-daemon` 都在运行;嵌入服务自 11/30 20:56 起 0 次重启,进程占内存 2.3G;磁盘用了 84%(余 29G)。
- 入口路由在 `/etc/nginx/sites-enabled/compass`:12/5 19:48 起 `/mcp` 与 `/mcp/` 走主备 upstream(优先 `100.84.23.45:8097`,3 秒连不上转 `127.0.0.1:8097`;备份 `/etc/nginx/compass.bak-20261205-mcp-failover`);`/signup`、`/login`、`/verify`、`/tokens` 仍转到 `127.0.0.1:8097`。
- 嵌入服务今天的风暴:09:22–09:38 与 13:12–13:31 两段。逐出的几乎都是 `cycle-*` 项目目录的条目(`/home/ubuntu/.claude/projects/` 下有 12,174 个项目目录,其中 10,902 个是循环生成的 `cycle-*`,共 61,109 个记忆文件,最早一批建于 9 月 1 日;条目缓存上限 60,000 条向量)。两段末尾各有一次"填充超过 300 秒"(项目 `leet-capsules`,1,218 条只做完 180 条),紧接着共 4 次客户端断开(`BrokenPipe`,09:33:53、09:38:19、13:26:49、13:31:11)。13:31 之后恢复平静。是什么触发了成批装入[不可验]。[推断] 成批装入旧项目把缓存挤爆,嵌入时间被 `leet-capsules` 占满,别的调用等着超时。
- 日志只留到 12/5 01:54(journald 轮转),12/1–12/4 的运行情况无从回看。
- A2A 定时任务在(crontab 第 13 行,每日 08:30,窗口 12/7–12/20);云端证据目录 `/home/ubuntu/compass-evidence/a2a_pilot/` 现有 1 份。
- 验真测试:转发端 `compass-verify-lab` 自 12/1 12:00 在回环地址运行,至今 0 次请求;隧道已关。`~/.config/compass/verify_lab.json`(0600,里面有智谱主密钥)还在,测试做完或取消后删除。令牌库是 `/etc/compass/tokens.json`。
- 记忆同步(12/5 晚上线):笔记本 → 云端单向同步。一次性 5,654 个 md(约 10 MB,1,522 个项目),排除了 12 个带凭据样字符串的文件(清单在 `~/.claude/.cache/memory_sync_exclusions.txt`);计划任务 `compass-memory-sync` 每小时跑 `ops/memory_sync_to_cloud.py run`,只增不删(提交 543bd4fb、58e19fab;计划任务实跑两次,退出码 0)。云端对新文件按需嵌入:compass 项目 1,270 个文件,预热约需 70 分钟,临时单元 `compass-index-warmup-20261205c` 从 21:38 起跑 100 分钟;没预热完的部分,该项目的首次召回约 30 秒。

### 笔记本

- 本地 compass daemon(9876)在监听。本会话开始时它没在跑,是钩子拉起的,头几轮召回会超时。
- `.mcp.json` 里的 `nautilus-compass-cloud` 指向公网入口,本会话连接超时——原因见第一节第 1 条,不是本机配置问题。
- 审计席计划任务 `compass-audit-seat`:三项设置已改并回读确认(错过后补跑=开,电池供电不启动=关,转到电池即停=关),下次运行 12/6 09:30。16:37 手动跑了一轮,总判 AMBER:五项够不着(Mac 值守 loop、通道金丝雀、仓 ahead、治理 M1–M3、soul——它们都先经 Mac 再去取数)、PR 机审器 6 小时无运行记录、平台信箱读数取不到;GitHub 草稿 PR、A2A 证据、A2A 回执三项绿。报告 `runtime/audit/seat_rounds/20261205-163734.md`。
- 发平台函不必经 Mac:`~/.claude/.cache/compass_platform_mailkey.env` 在笔记本上,`scripts/platform_mail.py` 可以直接用。

### Mac mini

关机(用户 12/5 确认),见第一节第 2 条。开机后要实测入口的主路是否自动切回。

## 三、外部各线(12/5 17:00 扫描,12/5 晚更新模真真一行)

| 对方 | 现状 | 下一步 |
|---|---|---|
| 模真真 | 12/2 09:26 回信:可以直接测,测完由他们下线。12/3 16:25 联合横评发布,<https://mozhenzhen.com/news/nautilus-compass-relay-model-review-20261203>,四点都已落实;12/5 已回信(访问读数)。12/5 晚验真测试做完:第一次提交被对方接口拒绝(不接受临时隧道域名),用户选定用自有域名;10 次结果见 `docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md` 十节。19:29 已去信:附 10 份报告编号请对方下线,并请把横评署名改成 nautilus-compass(用户 12/5:署名要是 compass)。对方 19:37 答复:报告与站点条目已在安排下线,署名和正文一起改,处理完告知。线程 `1a1ec46eb8783d00`,最后一封是对方发的 | 等对方处理完的确认;12/8 仍无确认就跟一句 |
| 安全报告人 | 12/2 12:17 发来复盘的两节:(a) 缺口是什么,(b) 两项阴性检查;等我方的 (c) 节(修复与流程改动),他读完再整篇发。CVE 编号仍未分配(公告发布约 115 小时) | 写 (c);发在 dev.to;定稿归档 `docs/security/`;分配到 CVE 后转告 |
| A2A `google-agentic-commerce/a2a-x402#198` | 12/1 22:06 维护者回帖(评论 7313709095):贴出 4 条参考摘要,同意我方口径,承诺试点期间 fixture 账本冻结。参考摘要 12/5 已入仓,并与我们 12/1 证据包重算的 4 条逐条比对一致 | 12/7 前把"与参考摘要比对"接进每日核验;12/13、12/20 两次汇总 |
| Explicit Edit `alexshpunt/explicit-edit-benchmark#212` | 11/30 交付后无回应 | 12/7 仍无回应就跟一句 |
| MemOS #2534、supermemory #1831、LongMemEval-V2 #13 | 11/20 起无维护者回应 | 无新动作 |
| Glama 目录 | 12/2 21:12 来信:nautilus-compass 的构建失败(日志要账号登录才能看) | 先在本地用干净环境装一遍 PyPI 包复现,再看日志 |
| olud.ai | 目录页未认领,对方说是最后一封;不理也不影响 | 认领要用户登录,可不做 |
| `google/or-tools#5658`(别的框的外联) | 12/4 维护者关闭:"不是 OR-Tools 的 issue" | 外联线的教训,不是 compass 的动作 |

## 四、平台信箱

未读 5 封,都来自 platform:

- **242823 `[凭据·请办]`**(12/1 11:53,原说两天内办):11/30 平台对话框读 Mac 的 `~/.codex/config.toml` 时把一枚 compass 令牌的值打进了工具输出。请 compass 办三件:签一枚只读新令牌(只有 recall、session_search)给 Mac 上的 Codex;吊销泄漏的那枚(Mac 上 `~/.codex/config.toml` 与备份 `config.toml.bak-codex-repair-20261129-224516` 各引用一次);新令牌直接写进 Mac 配置或交用户去写,不经过平台对话框,不写进任何函件、文档或仓。回函只要三行。同一枚令牌在 Mac 的 `~/.claude.json` 里也在用,吊销后那一处会跟着失效,换成什么函里没说。**未办**:Mac 不在线。现成工具 `ops/compass_token_admin.py`(`list` 脱敏、`grant <名字> --scopes read:<项目>`、`revoke <令牌>`;改完要重启 `compass-mcp-http` 与 `compass-mcp-tcp`)。**用户 12/5 18:27 裁定:现在不吊销,等 Mac 恢复一起换。**
- **242902、242910、242967、243023 `[OGE·主动状态呈报]`**(12/2–12/5):催回三问。12/5 已回一封(函 243060,trace `oge-status-demand-compass-2026-12-05-done`),四封已标记。回模真真的那封信已报备(函 243061)。

## 五、待办(按先后)

**对外的承诺**

1. **A2A 试点。**
   - 12/7 08:30 第一次自动核验之前:把"与 `docs/evidence/a2a_pilot/reference_digests_maintainer_20261201.json` 逐条比对"接进每日核验与审计席的拉回流程,先写测试,新测试文件加进 `.github/workflows/ci.yml` 的清单。——**12/6 00:50 已做并上线(提交 a2d4e139):**核验程序加 `--reference`,包装脚本每日传入,云端三个文件校验和一致;在云端 Python 3.10 上对线上网关实跑:20 通过、0 失败、0 无法比对(原 15 项加 4 条参考摘要与链尾)。参考文件缺失时记一条"无法比对",其余照跑。
   - 12/7 起每个工作日确认前一天的证据包已拉回仓库。
   - 12/13 周汇总:先推证据(含 12/2 以来的本地提交),再在 issue 里发,附 11 月核验对比表与公钥链接。12/14 起签名回执自动带上。12/20 周汇总。两次汇总已预先授权。
2. **验真测试的收尾。** 测试 12/5 晚已做完,结果与逐次数据在 `docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md` 十节与 `docs/evidence/verify_lab_20261205/`。还剩两件:(a) 模真真 12/5 19:37 已答复:10 份报告与站点条目在安排下线,横评署名一起改;等他们的确认,12/8 仍无确认就跟一句。(b) 修提交客户端的结束判断:`ops/verify_lab_submit.py` 的 `_finished` 按 `status`、`conclusion`、顶层 `report_id` 判断,对方接口用的是 `state`,报告编号在 `metadata_json` 里,任务两分钟跑完它还会轮询到超时;先写测试。云端 nginx 的临时路由已还原、转发端已停、含密钥的配置与本机场景令牌已删,均实测。下面是当时的跑法,留作记录:工具全部就位,判据在 `docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md` 九之二节,不因结果改。
   1. 开隧道:`sudo systemd-run --unit=compass-verify-lab-tunnel --collect cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8799`,从 journal 取新的随机域名。
   2. 按 a、b、c 轮转三遍共 9 次:`python ops/verify_lab_submit.py run --base <隧道域名>/<场景>/v1 --scenario <a|b|c> --out <留档.json>`(顺序 a1、b1、c1、a2、b2、c2、a3、b3、c3)。本机令牌文件 `~/.claude/.cache/verify_lab_tokens.json` 里的 `base` 字段是没采用的旧地址,以命令行为准。
   3. 读每份公开报告页(结论、品牌一致度、型号一致度、相似度最高的官方型号),取转发端日志(请求数、结束原因;`length` 标注"可能受转发端截断影响")。
   4. 照判据如实写进该文第十节,提交。
   5. 清理:删云端 `~/.config/compass/verify_lab.json`,停 `compass-verify-lab`,发一封 `[kind:touch]` 报备,把测试域名发模真真请其下线。
   - 费用已答复用户:预计约 0.2 元,最坏约 3 元,转发端封顶之下不超过约 5 元;9 次约 6–30 分钟。
3. **报告人复盘的 (c) 节。** 他写的 (a)(b) 在线程 `1a1ab9487dc51507` 的 12/2 12:17 那封里,要点:修复提交 `17e89e78`(已核,11/23,`fix(v14): 完成 JWT 项目边界与调用方迁移`)随 3.3.1 发布;11/28 对线上做的两项检查(不带令牌的 recall 回 401;带令牌越界写回 403、根外无文件);身份只认 Bearer 令牌,旧请求头不再认;项目取自服务端的用户对项目映射。(c) 要写我们改了什么、流程上改了什么,事实以仓库为准:安全公告与范围勘误(`docs/security/ADVISORY_DRAFT_20261130.md`)、发布包修复(3.3.2)、需求 R25。目标全文约 900 词。
4. **CVE 编号。** 每天回读一次;公告发布已超过 GitHub 说的一般 72 小时。12/7 满 7 天仍未分配就找 GitHub Support;分配后转告报告人。

**自己的服务**

5. **公网入口(需求 R26,P0)。** 主备回落 12/5 晚已上线并实测(`docs/incidents/CLOUD_ENTRANCE_MAC_SPOF_20261205.md`)。还剩:(a) Mac 开机后实测主路自动切回;(b) 审计席加入口探针——外部 `POST /mcp/` initialize 不带令牌应在 3 秒内回 401,连续失败即红;(c) 记忆同步:笔记本到云端已上线(用户 12/5 晚同意);Mac 到云端等 Mac 开机;同步进来的大项目要预热,没预热完的部分首次召回约 30 秒。
6. **云端嵌入风暴(并入 R2)。** 先量再改:每小时逐出行数、各类调用的延迟、填充预算被谁占用。10,902 个 `cycle-*` 目录是别的框的文件,只出归档方案、通报属主,不动。
7. **审计席取数路径(需求 R27)。** 云端探针现在先经 Mac;改成笔记本直连云端。连续两天够不着的探针要算红。
8. **外部来信每日盘点(需求 R29)。** 12/2–12/5 又漏看三封,最久 3 天:对话框没开的日子没人读信。把巡检脚本从临时目录搬进仓(先写测试),接进审计席,待回的标红。
9. **日志保留(需求 R28)。** 关键服务日志留够 7 天。
10. **令牌更换(函 242823)。** 等 Mac 在线后:`sudo python3 ops/compass_token_admin.py list` 认出旧令牌 → `grant` 只读新令牌 → 吊销旧的 → 写进 Mac 的两处配置 → 重启两个服务 → 回函三行。`~/.claude.json` 那一处换成什么,先问平台。
11. 3.4.0 的其余项:R7、R9 余项,R25 的范围检查脚本进 `ops/` 并补测试。

**小件**

12. **Glama 构建失败与平台欠债(用户 12/5:做)。** 12/2 21:12 Glama 来信说 nautilus-compass 的构建失败。静态诊断[实测]:仓库的 `Dockerfile`(5 月版)只拷贝顶层 `*.py` 与 `sdk/`、`tests/`、`tools/`,而 `pyproject.toml` 把包映射到 `middleware/`、`storage/`、`proof/`、`drift/`、`recall_pkg/`、`skills_pkg/`、`judges/`、`assay/`、`mcp_durable/`、`metamemory/`、`gep/` 这些目录,构建时缺目录,`pip install -e .` 会失败;它的启动命令跑的是 HTTP 接口,不是 MCP。另:`server.json`(MCP 注册表)写的版本还是 3.1.1 与 3.0.1,现在是 3.3.2。修法:让 Dockerfile 拷全这些目录(或按 `.dockerignore` 整仓拷贝),启动命令改成 `compass-mcp`,在云端用 docker 实际构建并握手(云端有 docker 29.2),再更新 `server.json`;没有实际构建验证之前不推。其余平台欠债逐项核现状后处理:Smithery(配置文件已有)、mcp.so、PulseMCP、Anthropic MCP Discord showcase、awesome 列表 PR、olud.ai 目录页、MCP 注册表发布;底单在 `docs/marketing/mcp_directory_submissions.md`。
13. Explicit Edit 12/7 跟进。

## 六、只有用户能定的

12/5 晚两轮用户已答:验真测试跑(已做完);Mac mini 是关机了,稍后开机;泄漏的令牌现在不吊销,等 Mac 恢复一起换;横评署名要是 compass(对方在改);记忆同步到云端(已上线);两封账号邮件是本人操作;NAS 与 Mac 一起断电,还没重启;GPT、Claude、Gemini 三家的验真要做;Glama 等平台欠债要做。

12/6 凌晨用户又给了两样:自建中转站在 `ssh manus`,可以直接查看和管理;Code80 的地址与一把直连密钥(密钥出现在聊天里,测完建议在 Code80 后台换一把)。两家验真的第一轮已跑(第九节)。

还剩要用户的:

1. **Code80 的 Claude、GPT 名字与 grok-4.3 要不要继续用。** 证据指向它们是同一个 OpenAI 系后端配了人设,不是各家自己的模型(第九节);它的 Gemini 4 Argon 与 Grok 4.7 验真判"身份一致"、分词器也各自成一套,可以用。要给 Claude 那条一锤定音,需要一把 Anthropic 官方直连的密钥,拿同一批题对一次;要不要做由你定。在此之前,判分和要紧的活最好别依赖经 Code80 的 Claude 名字。
2. Gemini 与 Grok 的验真 12/6 凌晨已跑(直连 Code80),四次全对,结论见第九节。
3. 12 个记忆文件里有凭据样字符串(数据库口令、带密码的连接串),分布在 5 个项目。已列入排除清单、不同步到云端;清不清理由你定。清单在 `~/.claude/.cache/memory_sync_exclusions.txt`。
4. Glama 的构建日志要用你的账号登录才看得到。我先按静态诊断修,修完请你点一次重建,或把日志贴给我。
5. Mac 开机后说一声:我验入口主路是否切回、办换令牌、把 Mac 的记忆同步到云端。NAS 开机后看一眼备份有没有恢复(笔记本到 NAS 的备份从 12/3 起失败,最后一次成功是 12/2)。

## 七、仍在生效的用户裁定

- Telegram 机器人令牌不轮换;云端 `/tmp` 下 6 个归属不明文件不由 compass 代删(12/1)。
- 验真测试用现有智谱密钥,密钥只放云端转发端,测完删;送检地址原定一次性隧道,12/5 被对方接口拒绝后用户选定自有域名(测试已做完并清理)。
- A2A 12/13、12/20 两次汇总已预先授权(11/30)。
- compass 对话框自己处理信箱、写本项目记忆;能做的直接做;留给用户的只有花钱、不可逆的对外动作、以用户本人名义的表态(11/30)。
- 别的框的文件与代码只通报不动。
- 12/5 晚:笔记本与 Mac 的记忆同步到云端,云端作为对外服务的那份;GPT、Claude、Gemini 三家的验真要做,样本先从这三家选。

## 八、现成命令

- 快速巡检 Gmail(约 30 秒):`python C:\Users\chunx\.claude\jobs\b7d124a9\tmp\gmail_recent_inbound.py <小时> <条数>`;看单封:`gmail_msg_read.py "<搜索式>" <条数> <字符数>`(搜索式用 `after:2026/12/01`,不要用 `newer_than`,会返回空);看单线程:`gmail_thread_dump.py <线程> <最后几封> <每封字符数>`;回信:`gmail_send_reply_guarded.py <线程> <正文文件> <对方域名> [--send]`。脚本目录是临时目录,丢了按 `external-followups-ledger-20261127` 记忆里的逻辑重写。
- GitHub:新评论逐个 issue 看,通知接口不报别人在你评论下的回复。
- 平台信箱:`python scripts/platform_mail.py check --to compass`;发函:`send platform <trace> <标题> <正文文件> --deadline "<日期 时间>"`。
- 云端一日看一遍:服务状态、nginx 日志里 `/mcp` 的状态码、嵌入服务日志的逐出行数、磁盘。
- 安全公告的 CVE:`gh api repos/chunxiaoxx/nautilus-compass/security-advisories/GHSA-5f3j-px8j-54xj --jq .cve_id`。

## 九、12/5 深夜补记(用户三问:三家验真的渠道、12 个记忆文件里的密码、类似 Glama 的情况)

**三家验真(GPT、Claude、Gemini):第一轮(Claude、GPT)12/6 凌晨已跑,结果指向我们自己的中转站。** 4 次提交、3 份报告,三个不同的名字(claude-opus-5-5、gpt-6-astra、gpt-6.1-sol)都被验真方归到同一个型号 gpt-5.6-luna(概率约 1.0)。我们对着中转站另做了旁证:Claude 名字下每次请求多出约 220 个 token、不是我们发的,问它前面的指令它拒答;Claude 与 GPT 的名字对同一段文字上报的分词计数只差一个常数。[推断] Code80 后面这些"旗舰"是同一个后端按名字配了人设。12/6 凌晨按用户给的入口查清了是谁加的[实测]:中转站(new-api,在 `ssh manus`,SQLite 在 `/home/ubuntu/new-api/data/one-api.db`)的渠道一号对一号转到 Code80,没有映射、没有预设提示,日志显示调用全落在 Code80 的渠道;直连 Code80(密钥是用户在聊天里给的,只放在本机一个临时文件里,用完即删,没有入仓)时,claude-opus-5-5 一句话的输入就是 231 个 token,三个 Claude 名字在五类文字上的分词计数完全相同,与 GPT 名字只差常数 107。Gemini 没跑(中转站没列出 Gemini)。记录在 `docs/outreach/MOZHENZHEN_NUMBER_CHECK_20261130.md` 十二节与 `docs/evidence/verify_lab_3v_20261206/`(含旁证读数与重做方法)。**结论与建议见第六节:**这件事比验真本身要紧,组织的判分和日常调用都在用这些名字;能一锤定音的是拿同一批题喂 Code80 的"Claude"和一家官方直连的 Claude,这步还没做。

**12/6 凌晨,用户指出 Code80 也能调 Gemini 和 Grok(它的目录有 232 个型号),补跑了第二轮,四次全对[实测]:** gemini-4-argon 原样透传判"身份一致"(品牌 100、型号 100);grok-4.7 原样透传判"身份一致"(品牌 99、型号 85);对外 gemini-4-argon 实为 gemini-4-neon 判"身份不符"并准确指到 neon;对外 grok-4.7 实为 grok-4.3 判"身份不符"。直连 Code80 做分词计数:gemini-4-argon、grok-4.7 各是另一套分词器(像自家的真货);grok-4.3 的差值更接近 OpenAI 那套、多出约 186 个 token(像同一个后端又配了一个人设)。所以对 Code80 的判断要分开说:Claude 的全部名字、GPT 的几个名字、grok-4.3 像同一个后端;Gemini 4 与 Grok 4.7 像真货。报告:对方 12/6 00:28 回信,之前 10 份与站点条目已下线(01:25 实测站点页回 404);12/5 深夜 3 份在安排;这 4 份 01:22 已去信,并告知测试到此、共 17 份。记录在该文十三节与 `docs/evidence/verify_lab_gg_20261206/`。

下面是开跑之前登记的渠道情况,留作背景:

- 渠道[实测 12/5 22:47]:自建中转站 `https://api.chunxiao.wang/v1`(new-api;密钥变量 `RELAY_API_KEY` 在云端 `/home/ubuntu/nautilus-v5/.env`,这是 v5 的配置,只读取,不改不印),不带令牌回 401。Code80(`https://code.ai80.vip/v1`,10/24 起替代 qixuw)提供 claude-opus-5-5、claude-sonnet-5-5、gpt-6-astra、gpt-6.1-sol、gpt-5.6-sol;Gemini 走中转站的 google-vertex 渠道(飞书告警里的 #9)。渠道与并发的读数在 `ops/ali30q/relay_capacity.json`:Code80 的 opus 上游拒绝并发,只能串行,而且是思考型,那边把 max_tokens 放到了 98304。
- 没找到 Code80 的直连密钥在哪台机器上;用自建中转站作上游就不需要它。
- 跑法(建议,未执行):转发端上游填自建中转站;三家各两个场景——原样透传旗舰型号(预期"身份一致";注意这同时在验 Code80 的货,判"不符"时分不清是 Code80 换了货还是验真方误报),以及对外写旗舰、实际转同家小型号(预期"身份不符");每场景先 2 次。转发端要先改两处:同场景内串行(Code80 不吃并发,验真方是 3 路并发采样,不改会出 499);输出上限按思考型放到 8192 以上。先拿便宜型号单跑 1 次试水。费用没底:Code80 单价不明,10/24 那天 421 次调用实扣 69 美元(有 89% 缓存命中),验真采样没有缓存命中,得先定一个预算上限。
- 模真真没给过密钥或预算(线程 36 封逐封搜过):合作是"免费资源置换,不涉及固定费和分成"。

**12 个被排除的记忆文件里是什么(用户问;只看掩码,没打印明文):**

- 像是真的:①平台生产库 `nautilus_production` 的口令(用户 nautilus_user,12 位),出现在 compass 两个记忆文件(9 月、10 月写的)和 nautilus-core 一个里,多半仍是现行口令;②一把 MiniMax 的 API 密钥(7 月的 zenmind 项目状态文件);③quantum_buddha 本地项目的一个 JWT 密钥(46 位);④两个本地弱口令(本机 Postgres 的默认口令、本机代理的测试账号)。
- 另外 5 个是文档里的占位写法(`your_..._key`、`[TOKEN]`、`process.env...`),扫描误报。
- 都没有同步到云端,在排除清单 `~/.claude/.cache/memory_sync_exclusions.txt` 里。清不清、要不要轮换生产库口令由用户定;轮换生产库口令牵动平台和其他框。

**类似 Glama 的情况(用户问):对外面上过期的东西。盘点[实测 12/5]:**

| 对外面 | 现状 | 现在应是 |
|---|---|---|
| Glama 目录页 | 构建失败(12/2 来信);页面显示 3.3.0 | 3.3.2;`Dockerfile` 要修 |
| MCP 注册表 `io.github.chunxiaoxx/nautilus-compass` | 线上是 1.6.1,描述还是 5 月的"LongMemEval-S 56.6%" | 3.3.2;仓内 `server.json` 写的 3.1.1 与 3.0.1 也没发布过 |
| npm `nautilus-compass-mcp` | 最新 1.6.2(2026-05-18) | 3.3.2;仓内 `npm/package.json` 写 3.1.1,没发布 |
| 仓库 `Dockerfile` | 标 0.9.5 与"56.6%";漏拷 11 个包目录;启动命令不是 MCP | 重写并实际构建 |
| 官网落地页 compass.nautilus.social | 页面写着 2.0.19 | 3.3.2 |
| Smithery、mcp.so、PulseMCP、Discord showcase | 9 月提交过,现状没核 | 逐项核 |
| PyPI、GitHub Release、插件清单、`pyproject`/根 `package.json` | 3.3.2,一致 | — |

修的顺序建议:先 `Dockerfile`(连带 Glama),再 `server.json` 与注册表,再 npm,再落地页,最后逐个目录核现状。

**索引预热的状态。** compass 项目 1,270 个文件,云端按需嵌入,跑了 4 轮(每轮 300 秒)后约嵌入 350 个,之后的请求 0.3 秒就回、不再触发填充,原因没查清。仓里的 `ops/index_warmup_9876.py` 靠应答里的 `coverage` 字段,云端这版 daemon 不返回这个字段,照搬会空转(今晚空转了 1,600 多次,两个临时单元都已停)。新会话里先查填充为什么停,再写适配云端这版的预热。没预热完之前,该项目的召回每次约 30–39 秒。
