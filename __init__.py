"""nautilus_compass · cross-agent memory layer for the Nautilus platform.

Provides:
  · BGE-m3 dense recall + bge-reranker-v2-m3 cross-encoder reranking
  · MCP server (Claude Desktop / Cline / Cursor compatible)
  · A2A protocol adapter for cross-agent message routing
  · Drift detector (anchor-based · AUC=0.92)
  · Session writer / search / drift-history utilities

Submodules are exposed lazily; import only what you need to keep startup fast.
"""
import os as _os
import sys as _sys

__version__ = "3.3.2"

# 2026-11-30 · 安装态导入兜底(修 pip 安装后 compass-mcp 启动即崩,见 3.3.2 发布说明)。
# 本包把仓库根目录整体映射成 nautilus_compass,而包内代码一直按仓库根目录的写法互相导入——
# mcp_server.py 顶层的 `from mcp_durable.event_store import EventStore`,以及各工具函数里的
# `from recall import …`、`import drift_history` 等 27 处。从仓库运行时仓库根目录在 sys.path 上,
# 这些导入成立;pip 安装后不成立,于是 `compass-mcp` 一启动就报 ModuleNotFoundError。
# 这里把包所在目录追加到 sys.path 的末尾:排在它前面的路径优先,本包不会抢占别的同名模块。
# 这是兜底而不是长策——把包内导入改成显式的相对导入,列入 3.4.0 的需求
# (docs/soul/NEXT_VERSION_REQUIREMENTS_20261130.md 的 R9)。
_HERE = _os.path.dirname(_os.path.abspath(__file__))
if _HERE not in _sys.path:
    _sys.path.append(_HERE)
