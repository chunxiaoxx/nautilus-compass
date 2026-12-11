"""JWT 导入位置与错误语义——2026-12-11 8770 事故的回归守卫。

事故:12/10 云机用户站点目录被删的窗口里补位的 worker 起在缺 jose 的环境,
`from jose import jwt` 藏在函数体内,进程照常起、端口照常通,登录 20 小时里
598 次回 500;drift_check 的 `except Exception` 又把导入失败吞成 401"鉴权失败",
把诊断引向令牌而不是环境。

两条守则:
  1. jose 的导入必须留在模块顶层——起不来就当场暴露,不做带病服务。
  2. 401 只留给令牌本身的问题(JWTError 及其子类);其余异常不得冒充鉴权失败。
"""
import ast
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_DIR))

MODULE = PLUGIN_DIR / "compass_http_v09.py"

from tests.test_http_server_e2e import _make_test_app  # noqa: E402


def test_jose_import_lives_at_module_top_not_inside_functions():
    """jose 懒导入回归守卫:函数体内不得再出现 jose 的 import。"""
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                names = []
                if isinstance(sub, ast.Import):
                    names = [a.name for a in sub.names]
                elif isinstance(sub, ast.ImportFrom) and sub.module:
                    names = [sub.module]
                if any(n.split(".")[0] == "jose" for n in names):
                    offenders.append(f"{node.name}:{sub.lineno}")
    assert offenders == [], f"jose import 回到了函数体内: {offenders}"


@pytest.fixture()
def app(tmp_path):
    return _make_test_app(tmp_path / "test.db")


def _drift_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "X-Tenant-ID": "u_e2e"}


def test_garbage_token_is_401(app):
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/v1/drift_check", json={"prompt": "hello world query"},
                    headers=_drift_headers("not-a-jwt-at-all"))
    assert r.status_code == 401


def test_expired_token_is_401(app):
    import time as _t

    from fastapi.testclient import TestClient
    from jose import jwt as jose_jwt

    expired = jose_jwt.encode({"user_id": "u_e2e", "iat": _t.time() - 100,
                               "exp": _t.time() - 10},
                              "test-secret-not-for-prod", algorithm="HS256")
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/v1/drift_check", json={"prompt": "hello world query"},
                    headers=_drift_headers(expired))
    assert r.status_code == 401


def test_decode_bug_is_500_not_disguised_401(app, monkeypatch):
    """jwt.decode 里的非令牌异常必须浮出来(500),不得被吞成 401。"""
    from fastapi.testclient import TestClient

    def broken_decode(*a, **k):
        raise RuntimeError("environment exploded")

    import compass_http_v09
    monkeypatch.setattr(compass_http_v09.jwt, "decode", broken_decode)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/v1/drift_check", json={"prompt": "hello world query"},
                    headers=_drift_headers("whatever-token"))
    assert r.status_code == 500, f"got {r.status_code}: {r.text}"


def test_token_without_user_id_claim_is_401(app):
    """签名合法但缺 user_id 的令牌是坏令牌(401),不是内部错误。"""
    from jose import jwt as jose_jwt

    import compass_http_v09
    token = jose_jwt.encode({"region": "cn-shanghai"},
                            "test-secret-not-for-prod", algorithm="HS256")
    with pytest.raises(Exception) as ei:
        compass_http_v09.auth_user(authorization=f"Bearer {token}")
    assert getattr(ei.value, "status_code", None) == 401


def test_decode_bug_in_auth_user_propagates(app, monkeypatch):
    def broken_decode(*a, **k):
        raise RuntimeError("environment exploded")

    import compass_http_v09
    monkeypatch.setattr(compass_http_v09.jwt, "decode", broken_decode)
    with pytest.raises(RuntimeError):
        compass_http_v09.auth_user(authorization="Bearer whatever-token")
