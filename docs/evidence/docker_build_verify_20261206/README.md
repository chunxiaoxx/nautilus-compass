# Docker 镜像实际构建与握手 · 2026-12-06

[实测] 在云机上用 docker 29.2.1 从仓库分支实际构建,并起了容器做 MCP 握手。`cloud_build_and_handshake.txt` 是当时从云机取回的原始摘录。

**构建的是哪个提交:** `107c3562`(临时分支 `verify/docker-20261206`,构建完已删)。主分支的 `6569ca01` 只比它多一处 HTTP 接口版本常量与一份发布说明,Dockerfile、.dockerignore、pyproject.toml 完全相同。

**三次构建**

| 次 | 结果 | 原因 |
|---|---|---|
| 1 | 失败 | `pip install -e '.[http,daemon,e2ee]'` 解析不出 `rank-bm25>=0.2.6`——PyPI 上只有 0.1、0.2、0.2.1、0.2.2。这是 11/30 写进 pyproject 的一处错,发布的 3.3.2 元数据里也在 |
| 2 | 中止 | 浅克隆没更新到修好的提交,发现后手动停掉 |
| 3 | 成功 | 依赖安装一步 124 秒;镜像 2.24 GB(`a80e5a34`) |

**镜像里有什么:** `/app` 7.0 MB。仓库检出是 626 MB(其中题包 `vtf/` 380 MB、运行产物 `runtime/` 137 MB),.dockerignore 把用不到的挡在外面;`ops/` 只留顶层模块(116 项)。

**MCP 握手(stdio,镜像的默认命令 `compass-mcp`)**

```
initialize  -> serverInfo {"name": "nautilus-compass", "version": "3.3.2"},protocol 2024-11-05
tools/list  -> 18 tools
```

容器里调了一个工具:`verbatim_recall(source="repo")` 返回 `repo: 1600 chunks of documents in /app · 5 hits`——镜像里带着仓库文档,原文召回这一路在容器里能跑。

**HTTP 接口(docker-compose 里 `compass-api` 的启动命令)**

- 第一次:容器启动即退出,退出码 3。`/healthz` 起不来,原因是 `init_db()` 要在 `/var/lib/compass` 建库,非 root 用户没有权限。Dockerfile 补建这个目录后再构建。
- 第二次:容器在运行,`/healthz` 回 200,正文 `{"status":"ok","service":"compass-gateway","version":"1.0.1",…}`。

**没验到的两处,照记**

1. `/healthz` 自报的 `1.0.1` 是 `compass_http_v09.py` 里的旧常量,源码里已改成 3.3.2 并进了版本同步检查(`6569ca01`),但镜像是改之前构建的,没有为这一行再构建一次。
2. 镜像 2.24 GB,里面带着 CPU 版 torch。Glama 那边构建要多久、有没有上限,这边测不了;他们显示的构建状态要登录才看得到。

**云机上留下的东西:** 构建缓存 4.23 GB(`docker system df` 里全部可回收),构建目录与验证镜像已删。
