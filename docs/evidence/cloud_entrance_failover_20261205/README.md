# 云端召回入口主备回落的脚本与探针(2026-12-05)

经过与读数在 `docs/incidents/CLOUD_ENTRANCE_MAC_SPOF_20261205.md`。

- `nginx_mcp_failover.py`:在云端以 root 运行的一次性改动脚本。先备份站点文件,再在文件头加主备 upstream,并把两处 `/mcp` 的转发改用它;`nginx -t` 不通过就自动还原。重复运行会直接退出。
- `mcp_entrance_probe.py`:只读探针。initialize、tools/list,再对给定项目各做一次 recall。令牌从令牌库里挑一把只有读权限的,只进请求头,不打印。用法:`python3 - <入口地址> <tokens.json> <项目,逗号分隔>`。
- `mcp_recall_probe.py`:只读探针,验证本机那份记忆能不能召回。用法:`python3 - <入口地址>`(令牌库路径写死为 `/etc/compass/tokens.json`)。

三个脚本都只用标准库,不含任何凭据。
