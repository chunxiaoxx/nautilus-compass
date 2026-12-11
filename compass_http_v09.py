"""compass v0.9 · server-side gateway · FastAPI implementation.

替代 v0.7.2 的 compass_http.py (单 tenant) · 加 multi-user · multi-agent 写入支持.

部署:
  pip install fastapi uvicorn[standard] python-jose[cryptography]
  uvicorn compass_http_v09:app --host 0.0.0.0 --port 8765 --workers 4

环境变量:
  COMPASS_DB_PATH       默认 /var/lib/compass/compass.db
  NAUTILUS_JWT_SECRET   共享 JWT secret (跟 nautilus.social 同 secret · #1 fusion)
  COMPASS_REGION        cn-shanghai | eu-frankfurt | us-virginia
  COMPASS_DAEMON_HOST   bge-m3 daemon (默认 127.0.0.1:9876)

Endpoints:
  GET  /healthz                   健康检查
  POST /v1/auth/signup            注册 (邮箱+密码)
  POST /v1/auth/login             登录 → JWT
  POST /v1/observations           写单条 obs
  POST /v1/observations/batch     批量写
  GET  /v1/recall                 召回 (cross-agent + drift filter)
  GET  /v1/agents                 list 我的 agents
  POST /v1/agents/register        注册新 agent
  GET  /v1/profile                用户画像
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    from fastapi import FastAPI, Header, HTTPException, Depends, Query
    from fastapi.middleware.cors import CORSMiddleware
    from pydantic import BaseModel, Field
except ImportError:
    sys.stderr.write("compass_http_v09 needs fastapi · run: pip install 'fastapi[standard]'\n")
    sys.exit(1)

# 2026-12-11: jose 从函数体内提到顶层。此前藏在这四个调用点(auth_user / oauth token /
# _issue_jwt / drift_check),环境缺包的 worker 照常起、照常应答,登录 20 小时里 598 次
# 回 500 才被发现。顶层导入让起不来的 worker 当场暴露,而不是带病服务。
try:
    from jose import JWTError, jwt
except ImportError:
    sys.stderr.write("compass_http_v09 needs python-jose · run: pip install 'python-jose[cryptography]'\n")
    sys.exit(1)

DB_PATH = Path(os.environ.get("COMPASS_DB_PATH", "/var/lib/compass/compass.db"))
JWT_SECRET = os.environ.get("NAUTILUS_JWT_SECRET", "dev-secret-rotate-in-prod")
REGION = os.environ.get("COMPASS_REGION", "cn-shanghai")
DAEMON_HOST = os.environ.get("COMPASS_DAEMON_HOST", "127.0.0.1:9876")
SERVER_VERSION = "3.3.3"  # 2026-12-06 纳入版本同步检查:此前 /healthz 一直自报 1.0.1


def _daemon_score(query, candidates, timeout=5.0):
    """Score candidates against query via the bge-m3 daemon (TCP JSON line proto).

    Returns the list of cosine scores on success, or None on ANY failure
    (empty candidates / unreachable / timeout / bad response / parse error).
    Never raises — callers degrade to keyword recall when this returns None.
    """
    if not candidates:
        return None
    host, _, port = DAEMON_HOST.partition(":")
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, int(port or "9876")))
        s.sendall(
            (json.dumps({"action": "score", "query": query,
                         "candidates": candidates}) + "\n").encode("utf-8")
        )
        buf = b""
        while b"\n" not in buf:
            c = s.recv(65536)
            if not c:
                break
            buf += c
        resp = json.loads(buf.decode("utf-8").strip())
        return resp.get("scores") if resp.get("ok") else None
    except Exception:
        return None
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


# v1.5.3-access-log-injected
import threading as _alog_threading
from pathlib import Path as _alog_Path
_ALOG_FILE = _alog_Path(os.environ.get(
    "COMPASS_ACCESS_LOG_PATH",
    "/var/lib/compass/gateway_access.jsonl"
))
_ALOG_LOCK = _alog_threading.Lock()
try:
    _ALOG_FILE.parent.mkdir(parents=True, exist_ok=True)
except Exception:
    pass  # if dir not writable, _log_access will fail-soft anyway


def _log_access(method, path, status, latency_ms, client_host, rate_key,
                request_id, user_agent=""):
    """fail-soft access log · one jsonl line per request."""
    try:
        rec = {
            "ts": time.time(),
            "method": method,
            "path": path,
            "status": status,
            "latency_ms": latency_ms,
            "client": client_host,
            "rate_key": (rate_key or "")[:40],
            "rid": request_id,
            "ua": (user_agent or "")[:80],
        }
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with _ALOG_LOCK:
            with open(_ALOG_FILE, "a", encoding="utf-8") as fp:
                fp.write(line)
    except Exception:
        pass  # never block on logging failure


app = FastAPI(
    title="compass-gateway",
    version=SERVER_VERSION,
    description="Cross-agent memory layer for Nautilus platform · multi-user · multi-region",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://nautilus.social", "https://compass.nautilus.social",
                   "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



# ─── v1.4 BGE-m3 adapter · injected 2026-05-11 ─────────────────────
import socket as _v14_socket
import json as _v14_json
import os as _v14_os

_V14_HOST = _v14_os.environ.get("COMPASS_BGE_HOST", "127.0.0.1")
_V14_PORT = int(_v14_os.environ.get("COMPASS_BGE_PORT", "9876"))
# v1.5.3 · 3-tier fallback · local GPU 9876 first · cloud CPU 9886 fallback
_V14_PORTS = [_V14_PORT, 9886] if _V14_PORT == 9876 else [_V14_PORT]
_V14_ANCHORS = _v14_os.environ.get(
    "COMPASS_V14_ANCHORS",
    "/home/ubuntu/nautilus-compass/anchors_compass_marketing.json"
)
_V14_DEFAULT_PROJECT = _v14_os.environ.get("COMPASS_V14_PROJECT", "C--Users-chunx")
_V14_TIMEOUT_S = float(_v14_os.environ.get("COMPASS_V14_TIMEOUT_S", "8.0"))


def _v14_allowed_projects(user_id: str) -> set[str]:
    """Return the explicit user→project mapping for the v14 file store.

    The old v14 route had a process-wide default project and accepted a caller
    supplied project string.  That cannot establish ownership.  Until an
    explicit JSON mapping is configured, the safe result is an empty set.
    """
    raw = _v14_os.environ.get("COMPASS_V14_PROJECT_MAP", "").strip()
    if not raw or not user_id:
        return set()
    try:
        mapping = _v14_json.loads(raw)
    except Exception:
        return set()
    values = mapping.get(user_id) if isinstance(mapping, dict) else None
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return set()
    projects = set()
    for value in values:
        project = str(value).strip()
        if (
            not project
            or project in {".", ".."}
            or any(char in project for char in ("/", "\\", "\x00"))
        ):
            continue
        projects.add(project)
    return projects


def _v14_union_projects(user_id: str) -> set[str]:
    """Return the optional curated subset used by scope=user recall.

    Authorization remains COMPASS_V14_PROJECT_MAP. The union map can only
    narrow that set, never widen it. This keeps chronically slow or noisy
    projects explicitly addressable without blocking every union caller.
    """
    allowed = _v14_allowed_projects(user_id)
    raw = _v14_os.environ.get("COMPASS_V14_UNION_PROJECT_MAP", "").strip()
    if not raw:
        return allowed
    try:
        mapping = _v14_json.loads(raw)
    except Exception:
        return set()
    values = mapping.get(user_id) if isinstance(mapping, dict) else None
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return set()
    configured = {str(project).strip() for project in values}
    return allowed & configured


def _v14_require_project(user_id: str, project: Optional[str]) -> str:
    """Require a mapped project and reject an unscoped v14 request."""
    requested = str(project or "").strip()
    allowed = _v14_allowed_projects(user_id)
    if not allowed:
        raise HTTPException(403, "v14 project mapping unavailable")
    if (
        not requested
        or requested in {".", ".."}
        or any(char in requested for char in ("/", "\\", "\x00"))
        or requested not in allowed
    ):
        raise HTTPException(403, "project is not mapped to the authenticated user")
    return requested


def _call_v14_daemon(req, timeout=None):
    """v1.5.8 · Forward request to v1.4 BGE daemon · 3-tier fallback ladder.
    Try 9876 (local GPU via reverse tunnel) then 9886 (cloud CPU). Returns
    first ok=true. If all ports answered ok=false · return last daemon error
    (so caller can show real reason · not laundered 'unreachable'). Only
    returns None when EVERY port failed at transport layer (true unreachable)."""
    t = timeout if timeout is not None else _V14_TIMEOUT_S
    last_daemon_err = None
    for port in _V14_PORTS:
        try:
            s = _v14_socket.socket()
            s.settimeout(t)
            s.connect((_V14_HOST, port))
            s.sendall((_v14_json.dumps(req) + "\n").encode("utf-8"))
            buf = b""
            while True:
                c = s.recv(65536)
                if not c: break
                buf += c
                if buf.endswith(b"\n"): break
            s.close()
            d = _v14_json.loads(buf.decode("utf-8", errors="replace").strip())
            if d.get("ok"):
                return d
            # daemon answered but ok=false · stash · try next port
            last_daemon_err = d
        except Exception:
            continue
    return last_daemon_err  # may be None if every port failed at transport


def _v14_drift_check(prompt, tenant):
    """v1.4 BGE-m3 + real anchors. Returns v0.9-compatible response shape or None."""
    req = {
        "action": "drift",
        "query": (prompt or "")[:2000],
        "project": _V14_DEFAULT_PROJECT,
        "agent_type": tenant or "unknown",
        "anchors_path": _V14_ANCHORS,
    }
    d = _call_v14_daemon(req)
    if not d:
        return None
    drift = d.get("drift") or {}
    return {
        "score": round(float(drift.get("deviation", 0.0)), 3),
        "alignment": round(float(drift.get("alignment", 1.0)), 3),
        "deviation": round(float(drift.get("deviation", 0.0)), 3),
        "should_alert": bool(drift.get("should_alert", False)),
        "top_neg_hits": [
            {"text": txt, "cos": cos}
            for cos, txt in (drift.get("top_neg_hits") or [])
        ],
        "note": "v1.4 BGE-m3 · " + _V14_ANCHORS.rsplit("/", 1)[-1],
        "backend": "v1.4-bge-m3",
    }
# ─── end v1.4 adapter ─────────────────────────────────────────────


# ---- Rate limiting middleware (v0.9.5 · per-user-id token bucket · in-memory) ----

import time as _time
from collections import defaultdict, deque

_rate_buckets: dict[str, deque] = defaultdict(deque)
_RATE_LIMITS = {
    "free": 60,           # 60 req/min
    "pro": 600,
    "team": 600,
    "enterprise": 6000,
}


@app.middleware("http")
async def rate_limit_and_request_id(request, call_next):
    """Per-user rate limit + X-Request-Id tracing."""
    # 1. Inject request_id (audit + debug)
    rid = request.headers.get("X-Request-Id") or f"req_{uuid.uuid4().hex[:12]}"
    request.state.request_id = rid
    _alog_t0 = _time.time()  # v1.5.3 access log timer

    # 2. Rate limit (only for /v1/* · skip /healthz · /metrics · /a2a)
    path = request.url.path
    if path.startswith("/v1/") and not path.startswith("/v1/auth"):
        # Use X-User-ID header or anonymous IP for rate key
        rate_key = (request.headers.get("X-User-ID") or
                    (request.headers.get("Authorization") or "")[:32] or
                    request.client.host if request.client else "anon")
        now = _time.time()
        bucket = _rate_buckets[rate_key]
        # drop entries older than 60s
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        # default to free tier limit (server can lookup actual plan via auth_user · skipped here for speed)
        if len(bucket) >= _RATE_LIMITS["free"]:
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=429,
                content={"error": "rate limit exceeded · 60 req/min for free tier",
                         "request_id": rid},
                headers={"X-Request-Id": rid, "Retry-After": "60"},
            )
        bucket.append(now)

    response = await call_next(request)
    # v15 · Connection: close for low-freq /v1/v14/* paths · prevents
    # 10-15min idle race between V5 httpx pool and uvicorn keep-alive
    if path.startswith("/v1/v14/"):
        response.headers["Connection"] = "close"
    # v1.5.3 access log · idempotent · fail-soft
    try:
        _log_access(
            method=request.method,
            path=path,
            status=response.status_code,
            latency_ms=int((_time.time() - _alog_t0) * 1000),
            client_host=request.client.host if request.client else "",
            rate_key=str(rate_key) if "rate_key" in dir() else "",
            request_id=rid,
            user_agent=request.headers.get("user-agent", ""),
        )
    except Exception:
        pass
    response.headers["X-Request-Id"] = rid
    return response


# ---- DB ----

def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                email TEXT UNIQUE,
                region TEXT NOT NULL,
                passphrase_hash TEXT NOT NULL,
                encryption_salt BLOB NOT NULL,
                plan TEXT DEFAULT 'free',
                created_at TEXT NOT NULL,
                last_login_at TEXT
            );
            CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                agent_type TEXT NOT NULL,
                device_id TEXT,
                workspace TEXT,
                metadata TEXT,
                created_at TEXT NOT NULL,
                last_seen_at TEXT,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_agents_user ON agents(user_id);
            CREATE TABLE IF NOT EXISTS observations (
                obs_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                type TEXT,
                concept TEXT,
                drift TEXT,
                drift_signals TEXT,
                region TEXT NOT NULL,
                content_plain TEXT,
                encrypted_body BLOB,
                encryption_version TEXT,
                indexed BOOLEAN DEFAULT 0,
                FOREIGN KEY (user_id) REFERENCES users(user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_obs_user_ts ON observations(user_id, ts DESC);
            CREATE INDEX IF NOT EXISTS idx_obs_drift ON observations(user_id, drift);
        """)


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ---- Auth ----

def auth_user(authorization: Optional[str] = Header(None),
              x_user_id: Optional[str] = Header(None)) -> str:
    """Resolve user_id from Bearer JWT.

    2026-08-30 security fix: X-User-ID header-only 身份已关闭——公网 443
    曾可凭任意 X-User-ID 冒充任意用户读记忆。仅接受 Bearer JWT;
    携带 X-User-ID 时只作与 token 身份的一致性校验。
    """
    if authorization and authorization.startswith("Bearer "):
        try:
            payload = jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])
        except JWTError as e:
            # 2026-12-11:只把令牌自身的问题映射成 401;其余异常(如环境缺包)冒泡成
            # 500——此前 `except Exception` 把导入失败吞成 401,诊断被引向令牌。
            raise HTTPException(401, f"invalid JWT: {e}")
        uid = payload.get("user_id")
        if not uid:
            raise HTTPException(401, "token has no user_id")
        if x_user_id and x_user_id != uid:
            raise HTTPException(401, "X-User-ID does not match token identity")
        return uid
    raise HTTPException(401, "auth required (Bearer JWT)")


# ---- Pydantic models ----

class ObservationIn(BaseModel):
    obs_id: str = Field(..., pattern=r"^ob_[a-zA-Z0-9_]+$")
    user_id: str = Field(..., pattern=r"^u_[a-zA-Z0-9_]+$")
    agent_id: str = Field(..., pattern=r"^ag_[a-zA-Z0-9_]+$")
    agent_type: str
    ts: str
    meta: dict
    content: Optional[dict] = None
    encrypted_body: Optional[str] = None
    encryption_version: Optional[str] = None


class ObservationBatch(BaseModel):
    observations: list[ObservationIn]


class SignupIn(BaseModel):
    email: str
    passphrase: str
    region: str = "cn-shanghai"


class LoginIn(BaseModel):
    email: str
    passphrase: str


class AgentRegisterIn(BaseModel):
    agent_type: str
    workspace: Optional[str] = None
    device_id: Optional[str] = None
    metadata: Optional[dict] = None


# ---- Routes ----

@app.get("/healthz")
def healthz():
    # v1.6.3 · honest count · exclude unverified signups + test domain
    # (5/9 audit confirmed 305 raw users count was load-test residue;
    # only signups with a real login + non-test email count as customers.)
    with db() as conn:
        users = conn.execute(
            "SELECT COUNT(*) FROM users "
            "WHERE last_login_at IS NOT NULL "
            "AND email NOT LIKE '%@nautilus.local'"
        ).fetchone()[0]
        obs = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    return {
        "status": "ok",
        "service": "compass-gateway",
        "version": SERVER_VERSION,
        "region": REGION,
        "users": users,
        "observations": obs,
    }

@app.get("/compass/health")
def compass_health():
    """v1.5.6 · observability endpoint · daemon + load + recent errors + agent calls.
    Probes each tier of the BGE daemon fallback ladder + cloud resource state.
    Cron consumer: ops/compass_health_cron.sh · Telegram alert on degraded."""
    import socket as _sk
    import time as _t
    import subprocess as _sp
    import psycopg2 as _pg

    def _probe_daemon(host, port, timeout=2.0):
        s = _sk.socket()
        s.settimeout(timeout)
        t0 = _t.time()
        try:
            s.connect((host, port))
            s.sendall(b'{"action":"healthcheck"}\n')
            try:
                r = s.recv(4096)
            except Exception:
                r = b""
            # v1.5.7 · require >=1 byte response · sshd reverse tunnel
            # accepts connect but local-end-dead returns recv=0 · this
            # distinguishes "TCP reachable" from "daemon actually answering"
            if not r:
                return {"reachable": False,
                        "latency_ms": int((_t.time()-t0)*1000),
                        "error": "connected but no response (local end down?)"}
            return {"reachable": True,
                    "latency_ms": int((_t.time()-t0)*1000),
                    "resp_bytes": len(r)}
        except Exception as e:
            return {"reachable": False, "error": repr(e)[:120]}
        finally:
            try: s.close()
            except Exception: pass

    components = {
        "local_gpu_9876":   _probe_daemon("127.0.0.1", 9876),
        "cloud_cpu_9886":   _probe_daemon("127.0.0.1", 9886),
        "mcp_tcp_9877":     _probe_daemon("127.0.0.1", 9877),
        "http_gateway":     {"reachable": True, "self": True},
    }

    # load + memory
    load_avg = list(os.getloadavg())
    try:
        with open("/proc/meminfo") as f:
            mi = {ln.split(":")[0]: int(ln.split()[1]) for ln in f if ":" in ln}
        mem_avail_mb = mi.get("MemAvailable", 0) // 1024
    except Exception:
        mem_avail_mb = -1

    # agent_tool_calls last hour
    agent_calls = {}
    try:
        with _pg.connect(
            host="localhost", user="nautilus_user",
            password="nautilus2024", dbname="nautilus_production"
        ) as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT tool_name, count(*)
                FROM agent_tool_calls
                WHERE ts > NOW() - INTERVAL '1 hour'
                  AND tool_name LIKE 'compass%'
                GROUP BY 1 ORDER BY 2 DESC
            """)
            for tool, n in cur.fetchall():
                agent_calls[tool] = n
    except Exception as e:
        agent_calls = {"error": repr(e)[:120]}

    # recent errors from compass.service journal · last 5min
    recent_errors = []
    try:
        r = _sp.run(
            ["journalctl", "-u", "compass.service",
             "--since", "5 min ago", "--no-pager", "-p", "warning"],
            capture_output=True, text=True, timeout=3,
        )
        if r.stdout:
            lines = [ln for ln in r.stdout.splitlines() if ln.strip()][-10:]
            recent_errors = lines
    except Exception:
        pass

    # degraded reasons
    degraded = []
    if not components["local_gpu_9876"]["reachable"] and not components["cloud_cpu_9886"]["reachable"]:
        degraded.append("both BGE daemons down · only jaccard fallback remains")
    elif not components["local_gpu_9876"]["reachable"]:
        degraded.append("local GPU unreachable · fallback to cloud CPU (slower)")
    if not components["mcp_tcp_9877"]["reachable"]:
        degraded.append("MCP TCP server down · Claude Code dialogs cannot connect")
    if load_avg[0] > 8.0:
        degraded.append(f"load avg high: {load_avg[0]:.2f}")
    if 0 <= mem_avail_mb < 500:
        degraded.append(f"memory low: {mem_avail_mb} MB available")

    tier = "primary"
    if not components["local_gpu_9876"]["reachable"]:
        tier = "fallback" if components["cloud_cpu_9886"]["reachable"] else "jaccard-only"
    if not components["mcp_tcp_9877"]["reachable"]:
        tier = "down"

    return {
        "ok": len(degraded) == 0,
        "tier": tier,
        "ts": int(_t.time()),
        "components": components,
        "load_avg": load_avg,
        "memory_available_mb": mem_avail_mb,
        "agent_calls_last_hour": agent_calls,
        "recent_errors": recent_errors,
        "degraded_reasons": degraded,
    }



@app.post("/v1/auth/signup", status_code=201)
def signup(body: SignupIn):
    import secrets, hashlib
    user_id = f"u_{uuid.uuid4().hex[:10]}"
    salt = secrets.token_bytes(32)
    passphrase_hash = hashlib.scrypt(body.passphrase.encode(), salt=salt, n=16384, r=8, p=1, dklen=32).hex()
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        try:
            conn.execute("""
                INSERT INTO users (user_id, email, region, passphrase_hash, encryption_salt, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, body.email, body.region, passphrase_hash, salt, now))
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(409, "email already registered")
    write_audit(user_id, 'user.signup', 'user', user_id,
                metadata={'email_hash': hashlib.sha256(body.email.encode()).hexdigest()[:16],
                          'region': body.region})
    token = _issue_jwt(user_id, body.region)
    return {"user_id": user_id, "token": token, "region": body.region,
            "encryption_salt": salt.hex()}


@app.post("/v1/auth/login")
def login(body: LoginIn):
    import hashlib
    with db() as conn:
        u = conn.execute("SELECT * FROM users WHERE email = ?", (body.email,)).fetchone()
        if not u:
            raise HTTPException(401, "invalid credentials")
        salt = u["encryption_salt"]
        h = hashlib.scrypt(body.passphrase.encode(), salt=salt, n=16384, r=8, p=1, dklen=32).hex()
        if h != u["passphrase_hash"]:
            raise HTTPException(401, "invalid credentials")
        conn.execute("UPDATE users SET last_login_at = ? WHERE user_id = ?",
                     (datetime.now(timezone.utc).isoformat(), u["user_id"]))
        conn.commit()
    import random
    # sample 1/10 of login events to keep audit volume manageable (Stage 1 mitigation)
    if random.random() < 0.1:
        write_audit(u["user_id"], 'user.login', 'user', u["user_id"])
    token = _issue_jwt(u["user_id"], u["region"])
    return {"user_id": u["user_id"], "token": token, "region": u["region"]}


# ---- OAuth2 PKCE for 3rd-party agents (#2 fusion · v0.9.2) ----

# In-memory PKCE state · production should use Redis with TTL
_pkce_states: dict[str, dict] = {}  # state → {code_challenge, redirect_uri, client_id, expires}
_pkce_codes: dict[str, dict] = {}   # code → {user_id, code_challenge, expires}


@app.post("/v1/auth/oauth/authorize")
def oauth_authorize(client_id: str, redirect_uri: str, code_challenge: str,
                    code_challenge_method: str = "S256", state: str = "",
                    user_id: str = Depends(auth_user)):
    """Step 1 of PKCE: authorized user grants consent · server returns code.

    3rd-party agent flow:
      1. agent → redirect user to this endpoint with code_challenge (SHA-256 hash of verifier)
      2. user (already logged in via JWT) clicks Approve
      3. server returns code · user agent redirects back to agent with code
      4. agent calls /v1/auth/oauth/token with code + code_verifier
    """
    if code_challenge_method != "S256":
        raise HTTPException(400, "only S256 supported")
    code = f"oac_{uuid.uuid4().hex[:16]}"
    _pkce_codes[code] = {
        "user_id": user_id,
        "code_challenge": code_challenge,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "expires": int(time.time()) + 600,  # 10 min
    }
    write_audit(user_id, "oauth.authorize", "client", client_id,
                metadata={"redirect_uri": redirect_uri})
    return {"code": code, "state": state, "redirect_uri": redirect_uri}


@app.post("/v1/auth/oauth/token")
def oauth_token(code: str, code_verifier: str, client_id: str,
                redirect_uri: str):
    """Step 2 of PKCE: exchange code + verifier for access token."""
    import hashlib
    import base64

    rec = _pkce_codes.get(code)
    if not rec:
        raise HTTPException(400, "invalid or expired code")
    if int(time.time()) > rec["expires"]:
        del _pkce_codes[code]
        raise HTTPException(400, "code expired")
    if rec["client_id"] != client_id or rec["redirect_uri"] != redirect_uri:
        raise HTTPException(400, "client_id or redirect_uri mismatch")

    # Verify PKCE: SHA256(verifier) == challenge
    digest = hashlib.sha256(code_verifier.encode()).digest()
    derived = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    if derived != rec["code_challenge"]:
        raise HTTPException(400, "code_verifier does not match code_challenge")

    user_id = rec["user_id"]
    del _pkce_codes[code]

    # Issue access token (shorter than user token · 24h)
    with db() as conn:
        u = conn.execute("SELECT region FROM users WHERE user_id = ?",
                         (user_id,)).fetchone()
    region = (u or {}).get("region", REGION) if u else REGION
    access_token = jwt.encode({
        "user_id": user_id,
        "region": region,
        "client_id": client_id,
        "iat": int(time.time()),
        "exp": int(time.time()) + 86400,
    }, JWT_SECRET, algorithm="HS256")

    import random as _r
    # sample 1/10 of oauth.token events (Stage 1 mitigation)
    if _r.random() < 0.1:
        write_audit(user_id, "oauth.token", "client", client_id)
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": 86400,
        "client_id": client_id,
        "user_id": user_id,
    }


# ---- Profile aggregate (client-side encrypted_facts upload · v1.0 §5) ----

class EncryptedFactsIn(BaseModel):
    encrypted_facts: str          # AES-GCM blob (base64) · client computed
    encryption_version: str = "v1"
    derived_at: str
    source_obs_count: int


@app.post("/v1/profile/derive")
def profile_derive(body: EncryptedFactsIn, user_id: str = Depends(auth_user)):
    """Client computes encrypted_facts locally · uploads opaque blob to server.

    v1.0 §5 · server cannot read facts · only stores ciphertext.
    Client downloads later via GET /v1/profile · decrypts locally.
    """
    with db() as conn:
        try:
            conn.execute("ALTER TABLE profiles ADD COLUMN encrypted_facts TEXT")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE profiles ADD COLUMN derived_at TEXT")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE profiles ADD COLUMN source_obs_count INTEGER")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE profiles ADD COLUMN encryption_version TEXT")
        except sqlite3.OperationalError:
            pass
        # Make sure profiles table exists
        conn.execute("""
            CREATE TABLE IF NOT EXISTS profiles (
                user_id TEXT PRIMARY KEY,
                encrypted_facts TEXT,
                derived_at TEXT,
                source_obs_count INTEGER,
                encryption_version TEXT,
                version INTEGER DEFAULT 1
            )
        """)
        conn.execute("""
            INSERT INTO profiles (user_id, encrypted_facts, derived_at, source_obs_count, encryption_version)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                encrypted_facts = excluded.encrypted_facts,
                derived_at = excluded.derived_at,
                source_obs_count = excluded.source_obs_count,
                encryption_version = excluded.encryption_version,
                version = version + 1
        """, (user_id, body.encrypted_facts, body.derived_at, body.source_obs_count, body.encryption_version))
        conn.commit()
    write_audit(user_id, "profile.derive", "profile", user_id,
                metadata={"source_obs_count": body.source_obs_count})
    return {"ok": True, "user_id": user_id}


def _placeholder_keep_fmt():
    """no-op · keep file format clean"""
    return None


def _issue_jwt(user_id: str, region: str) -> str:
    return jwt.encode({
        "user_id": user_id,
        "region": region,
        "iat": int(time.time()),
        "exp": int(time.time()) + 30 * 86400,  # 30 days
    }, JWT_SECRET, algorithm="HS256")


@app.post("/v1/observations", status_code=201)
def ingest_obs(obs: ObservationIn, user_id: str = Depends(auth_user)):
    if obs.user_id != user_id:
        raise HTTPException(403, "user_id mismatch")
    if not (obs.content or obs.encrypted_body):
        raise HTTPException(400, "content or encrypted_body required")
    meta = obs.meta or {}
    with db() as conn:
        try:
            conn.execute("""
                INSERT INTO observations
                (obs_id, user_id, agent_id, ts, type, concept, drift, drift_signals,
                 region, content_plain, encrypted_body, encryption_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                obs.obs_id, obs.user_id, obs.agent_id, obs.ts,
                meta.get("type"), meta.get("concept"), meta.get("drift"),
                json.dumps(meta.get("drift_signals", []), ensure_ascii=False),
                REGION,
                json.dumps(obs.content, ensure_ascii=False) if obs.content else None,
                obs.encrypted_body, obs.encryption_version,
            ))
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(409, f"duplicate obs_id: {obs.obs_id}")
    # async: enqueue for bge-m3 indexing (out of scope for v0.9.0)
    return {"ok": True, "obs_id": obs.obs_id, "indexed_at": datetime.now(timezone.utc).isoformat()}


@app.post("/v1/observations/batch")
def ingest_batch(body: ObservationBatch, user_id: str = Depends(auth_user)):
    accepted = 0
    rejected = 0
    rejected_ids = []
    errors = []
    for obs in body.observations:
        if obs.user_id != user_id:
            rejected += 1
            rejected_ids.append(obs.obs_id)
            errors.append({"obs_id": obs.obs_id, "code": "USER_MISMATCH"})
            continue
        try:
            ingest_obs(obs, user_id=user_id)
            accepted += 1
        except HTTPException as e:
            rejected += 1
            rejected_ids.append(obs.obs_id)
            errors.append({"obs_id": obs.obs_id, "code": str(e.status_code), "message": e.detail})
    return {"ok": True, "accepted": accepted, "rejected": rejected,
            "rejected_ids": rejected_ids, "errors": errors}


@app.get("/v1/recall")
def recall(q: str = Query(...), top_k: int = 5, cross_agent: bool = True,
           drift: Optional[str] = None, agent_id: Optional[str] = None,
           user_id: str = Depends(auth_user)):
    # v0.9.0 minimum: 直接走 sqlite 关键词 + drift filter
    # v0.9.5: 加 daemon socket 走 bge-m3 真召回
    with db() as conn:
        sql = "SELECT * FROM observations WHERE user_id = ?"
        params = [user_id]
        if drift:
            sql += " AND drift = ?"
            params.append(drift)
        if not cross_agent and agent_id:
            sql += " AND agent_id = ?"
            params.append(agent_id)
        sql += " ORDER BY ts DESC LIMIT ?"
        params.append(top_k * 4)  # over-fetch for keyword filter
        rows = conn.execute(sql, params).fetchall()

    # v0.9.5: bge-m3 cosine via daemon · keyword fallback (zero regression) when
    # the daemon is unreachable / returns None / returns a misaligned vector.
    cand_texts = [(r["content_plain"] or "") for r in rows]
    sem = _daemon_score(q, cand_texts)  # bge-m3 cosine · None on any failure
    if sem is not None and len(sem) != len(rows):
        sem = None  # length mismatch · degrade rather than risk an index error

    q_lower = q.lower()
    hits = []
    for i, r in enumerate(rows):
        content = r["content_plain"] or ""
        if sem is not None:
            score = float(sem[i])  # semantic cosine
        else:
            score = 1.0 if q_lower in content.lower() else 0.5  # keyword (original behavior)
        hits.append({
            "obs_id": r["obs_id"],
            "agent_id": r["agent_id"],
            "score": score,
            "ts": r["ts"],
            "drift": r["drift"],
            "type": r["type"],
            "content_or_encrypted": json.loads(content) if content else None,
        })
    hits = sorted(hits, key=lambda h: -h["score"])[:top_k]
    return {"user_id": user_id, "query": q, "hits": hits,
            "ranker": "bge-m3" if sem is not None else "keyword"}




# ---- v0.9.6 · /v1/drift_check · prehook for V5/V6/Kairos · 2026-05-07 V7-M5 ----
@app.post("/v1/drift_check")
def drift_check(
    body: dict,
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    x_user_id: Optional[str] = Header(None, alias="X-User-ID"),
    authorization: Optional[str] = Header(None),
):
    """v1.4 adapter (2026-05-11) · BGE-m3 daemon primary · jaccard fallback.

    Wire-compatible with V5/V6/Kairos compass_client.py. Returns same shape:
    {score, alignment, deviation, should_alert, top_neg_hits, note}.
    """
    prompt = (body or {}).get("prompt", "")
    if not isinstance(prompt, str) or len(prompt.strip()) < 5:
        return {"score": 0.0, "alignment": 1.0, "deviation": 0.0,
                "should_alert": False, "top_neg_hits": []}

    # 2026-08-30 security fix: 身份只认 Bearer JWT——header 曾可单独冒充任意租户。
    user_id = x_tenant_id or x_user_id  # 仅为一致性保留,不再单独授权
    if authorization and authorization.startswith("Bearer "):
        try:
            payload = jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])
            user_id = payload.get("user_id") or user_id
        except JWTError:
            raise HTTPException(401, "invalid JWT")
    else:
        raise HTTPException(401, "auth required (Bearer JWT)")

    # PRIMARY · v1.4 BGE-m3 + real anchors
    v14 = _v14_drift_check(prompt, user_id or "unknown")
    if v14 is not None:
        return v14

    # FALLBACK · legacy jaccard (resilience if daemon down or cold-loading)
    if not user_id:
        raise HTTPException(401, "auth required (X-Tenant-ID or X-User-ID or Bearer)")

    # Pull last 50 red obs for this tenant
    with db() as conn:
        rows = conn.execute(
            "SELECT obs_id, content_plain FROM observations "
            "WHERE user_id = ? AND drift = 'red' "
            "ORDER BY ts DESC LIMIT 50",
            (user_id,)
        ).fetchall()

    if not rows:
        return {"score": 0.0, "alignment": 1.0, "deviation": 0.0,
                "should_alert": False, "top_neg_hits": [],
                "note": "no red anchor obs · cold start"}

    # Token bag for prompt
    import re as _re
    p_tokens = set(_re.findall(r"[\w一-鿿]+", prompt.lower()))
    if len(p_tokens) < 2:
        return {"score": 0.0, "alignment": 1.0, "deviation": 0.0,
                "should_alert": False, "top_neg_hits": []}

    hits = []
    for r in rows:
        text = (r["content_plain"] or "")[:500]
        t_tokens = set(_re.findall(r"[\w一-鿿]+", text.lower()))
        if not t_tokens:
            continue
        overlap = len(p_tokens & t_tokens)
        if overlap == 0:
            continue
        # jaccard
        union = len(p_tokens | t_tokens)
        cos = overlap / max(union, 1)
        hits.append({"anchor_id": r["obs_id"], "text": text[:120], "cos": round(cos, 3)})

    hits.sort(key=lambda h: -h["cos"])
    top = hits[:3]
    score = top[0]["cos"] if top else 0.0
    alignment = 1.0 - score
    deviation = score
    should_alert = score > 0.35

    return {
        "score": round(score, 3),
        "alignment": round(alignment, 3),
        "deviation": round(deviation, 3),
        "should_alert": should_alert,
        "top_neg_hits": top,
        "corpus_size": len(rows),
    }


@app.get("/v1/agents")
def list_agents(user_id: str = Depends(auth_user)):
    with db() as conn:
        rows = conn.execute("SELECT * FROM agents WHERE user_id = ?", (user_id,)).fetchall()
    return [dict(r) for r in rows]


@app.post("/v1/agents/register", status_code=201)
def register_agent(body: AgentRegisterIn, user_id: str = Depends(auth_user)):
    agent_id = f"ag_{body.agent_type}_{uuid.uuid4().hex[:8]}"
    with db() as conn:
        conn.execute("""
            INSERT INTO agents (agent_id, user_id, agent_type, device_id, workspace, metadata, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (agent_id, user_id, body.agent_type, body.device_id, body.workspace,
              json.dumps(body.metadata) if body.metadata else None,
              datetime.now(timezone.utc).isoformat()))
        conn.commit()
    return {"agent_id": agent_id}


@app.get("/v1/profile")
def profile(days: int = 90, user_id: str = Depends(auth_user)):
    with db() as conn:
        rows = conn.execute("""
            SELECT type, drift, agent_id FROM observations
            WHERE user_id = ? AND ts >= datetime('now', '-' || ? || ' days')
        """, (user_id, days)).fetchall()
    types = {}
    drifts = {}
    agents = {}
    for r in rows:
        t = r["type"] or "?"
        types[t] = types.get(t, 0) + 1
        d = r["drift"] or "?"
        drifts[d] = drifts.get(d, 0) + 1
        a = r["agent_id"]
        agents[a] = agents.get(a, 0) + 1
    return {
        "user_id": user_id, "days": days,
        "source_obs_count": len(rows),
        "summary": {
            "top_agents": sorted(agents.items(), key=lambda x: -x[1])[:5],
            "types": types,
            "drift_distribution": drifts,
        },
    }


# ---- Marketplace metrics (#5 fusion · public anonymized) ----

@app.get("/v1/agents/{agent_id}/public-metrics")
def public_agent_metrics(agent_id: str):
    """Anonymized agent metrics for Nautilus marketplace UI · no auth required.

    Returns aggregate drift distribution + obs count · no PII.
    Used to show 'agent reputation' on marketplace listings.
    """
    with db() as conn:
        agent = conn.execute("""
            SELECT agent_id, agent_type, last_seen_at, created_at
            FROM agents WHERE agent_id = ?
        """, (agent_id,)).fetchone()
        if not agent:
            raise HTTPException(404, "agent not found")
        # Aggregate drift (last 30d · only public stats)
        rows = conn.execute("""
            SELECT drift, COUNT(*) as n
            FROM observations
            WHERE agent_id = ? AND ts >= datetime('now', '-30 days')
            GROUP BY drift
        """, (agent_id,)).fetchall()
        total = conn.execute("""
            SELECT COUNT(*) FROM observations WHERE agent_id = ?
        """, (agent_id,)).fetchone()[0]

    drift_dist = {r["drift"] or "?": r["n"] for r in rows}
    n30 = sum(drift_dist.values())
    return {
        "agent_id": agent["agent_id"],
        "agent_type": agent["agent_type"],
        "created_at": agent["created_at"],
        "last_seen_at": agent["last_seen_at"],
        "obs_count_30d": n30,
        "obs_count_total": total,
        "drift_distribution_30d": drift_dist,
        "green_pct_30d": round(100 * drift_dist.get("green", 0) / max(n30, 1), 1),
        "red_pct_30d": round(100 * drift_dist.get("red", 0) / max(n30, 1), 1),
        "_note": "anonymized · no user_id · for Nautilus marketplace · 30d window",
    }


@app.get("/v1/profile/compatibility")
def profile_compatibility(other_agent_id: str, user_id: str = Depends(auth_user)):
    """Compute how compatible an agent is with the current user's style.

    Used by Nautilus marketplace to recommend agents to users · 'this
    agent matches your work patterns 73%'. No raw obs leak across users ·
    only aggregate stats compared.
    """
    with db() as conn:
        # User's own type distribution
        user_rows = conn.execute("""
            SELECT type, COUNT(*) as n FROM observations
            WHERE user_id = ? GROUP BY type
        """, (user_id,)).fetchall()
        user_dist = {r["type"] or "?": r["n"] for r in user_rows}
        # Agent's drift profile (any user · since this is a public agent)
        agent_rows = conn.execute("""
            SELECT type, drift, COUNT(*) as n FROM observations
            WHERE agent_id = ? GROUP BY type, drift
        """, (other_agent_id,)).fetchall()
        agent_type_dist = {}
        for r in agent_rows:
            agent_type_dist[r["type"] or "?"] = agent_type_dist.get(r["type"] or "?", 0) + r["n"]

    if not user_dist or not agent_type_dist:
        return {"compatibility": 0.5, "reason": "insufficient data"}

    # Cosine similarity over type distributions (simple aggregate)
    keys = set(user_dist) | set(agent_type_dist)
    u_total = sum(user_dist.values())
    a_total = sum(agent_type_dist.values())
    u_vec = [user_dist.get(k, 0) / u_total for k in keys]
    a_vec = [agent_type_dist.get(k, 0) / a_total for k in keys]
    dot = sum(x * y for x, y in zip(u_vec, a_vec))
    n_u = sum(x * x for x in u_vec) ** 0.5
    n_a = sum(x * x for x in a_vec) ** 0.5
    sim = dot / (n_u * n_a + 1e-9) if n_u and n_a else 0.5

    return {
        "user_id": user_id,
        "other_agent_id": other_agent_id,
        "compatibility": round(sim, 3),
        "user_type_dist": user_dist,
        "agent_type_dist": agent_type_dist,
    }


# ---- Audit log (compliance · v0.9.6+ · GDPR Art 5/30) ----

def init_audit_table():
    """Idempotent · creates audit_log table + index."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS audit_log (
                audit_id TEXT PRIMARY KEY,
                ts TEXT NOT NULL,
                user_id TEXT,
                action TEXT NOT NULL,
                resource_type TEXT,
                resource_id TEXT,
                ip_addr TEXT,
                user_agent TEXT,
                metadata TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_audit_user_ts ON audit_log(user_id, ts DESC);
            CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action, ts DESC);
        """)


# --- v0.9.1 Stage 1: async batched audit writer ---
import threading as _audit_threading
from collections import deque as _audit_deque

_audit_buffer = _audit_deque(maxlen=1000)
_audit_buffer_lock = _audit_threading.Lock()
_audit_thread_started = False
_audit_thread_lock = _audit_threading.Lock()
AUDIT_FLUSH_INTERVAL = 5.0  # seconds


def _audit_flush_once():
    """Drain buffer and bulk-insert in one transaction. Best-effort."""
    with _audit_buffer_lock:
        if not _audit_buffer:
            return 0
        rows = list(_audit_buffer)
        _audit_buffer.clear()
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.executemany("""
                INSERT INTO audit_log
                (audit_id, ts, user_id, action, resource_type, resource_id, ip_addr, user_agent, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, rows)
            conn.commit()
        return len(rows)
    except Exception as e:
        print(f"[audit] flush failed ({len(rows)} rows): {e}", file=sys.stderr, flush=True)
        # re-queue rows · so we don't lose them
        try:
            with _audit_buffer_lock:
                for r in rows:
                    _audit_buffer.append(r)
        except Exception:
            pass
        return 0


def _audit_flush_loop():
    while True:
        try:
            time.sleep(AUDIT_FLUSH_INTERVAL)
            n = _audit_flush_once()
            if n:
                print(f"[audit] flushed {n} rows", file=sys.stderr, flush=True)
        except Exception as e:
            print(f"[audit] loop error: {e}", file=sys.stderr, flush=True)


def _start_audit_thread():
    global _audit_thread_started
    with _audit_thread_lock:
        if _audit_thread_started:
            return
        t = _audit_threading.Thread(target=_audit_flush_loop, name="audit-flusher", daemon=True)
        t.start()
        _audit_thread_started = True
        print("[audit] background flusher started (interval=5s, maxlen=1000)", file=sys.stderr, flush=True)


def write_audit(user_id, action, resource_type=None, resource_id=None,
                ip=None, ua=None, metadata=None):
    """Append audit entry to in-memory buffer · flushed every 5s by background thread.

    Signature unchanged · 100% backward-compat. Failure-safe: never raises."""
    try:
        row = (
            f"aud_{uuid.uuid4().hex[:10]}",
            datetime.now(timezone.utc).isoformat(),
            user_id, action, resource_type, resource_id, ip, ua,
            json.dumps(metadata, ensure_ascii=False) if metadata else None,
        )
        with _audit_buffer_lock:
            _audit_buffer.append(row)
    except Exception as e:
        print(f"[audit] enqueue failed: {e}", file=sys.stderr, flush=True)
        # don't fail request if audit fails


@app.get("/v1/audit_log")
def get_audit_log(limit: int = 50, since: Optional[str] = None,
                  user_id: str = Depends(auth_user)):
    """User retrieves own audit_log entries · 90d retention (cron purges)."""
    with db() as conn:
        sql = "SELECT * FROM audit_log WHERE user_id = ?"
        params = [user_id]
        if since:
            sql += " AND ts >= ?"
            params.append(since)
        sql += " ORDER BY ts DESC LIMIT ?"
        params.append(min(limit, 500))
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


# ---- Prometheus metrics (production monitoring) ----

@app.get("/metrics")
def prometheus_metrics():
    """Scrape endpoint · Prometheus text format."""
    with db() as conn:
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        agents = conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
        obs_total = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        obs_24h = conn.execute("""
            SELECT COUNT(*) FROM observations WHERE ts >= datetime('now', '-1 day')
        """).fetchone()[0]
        try:
            audits_24h = conn.execute("""
                SELECT COUNT(*) FROM audit_log WHERE ts >= datetime('now', '-1 day')
            """).fetchone()[0]
        except sqlite3.OperationalError:
            audits_24h = 0
        drift_red_24h = conn.execute("""
            SELECT COUNT(*) FROM observations WHERE drift = 'red' AND ts >= datetime('now', '-1 day')
        """).fetchone()[0]
    metrics = [
        f"# HELP compass_users_total Total registered users",
        f"# TYPE compass_users_total gauge",
        f"compass_users_total {users}",
        f"# HELP compass_agents_total Total registered agents",
        f"# TYPE compass_agents_total gauge",
        f"compass_agents_total {agents}",
        f"# HELP compass_observations_total Total observations",
        f"# TYPE compass_observations_total counter",
        f"compass_observations_total {obs_total}",
        f"# HELP compass_observations_24h Observations last 24h",
        f"# TYPE compass_observations_24h gauge",
        f"compass_observations_24h {obs_24h}",
        f"# HELP compass_drift_red_24h Red drift events last 24h",
        f"# TYPE compass_drift_red_24h gauge",
        f"compass_drift_red_24h {drift_red_24h}",
        f"# HELP compass_audit_events_24h Audit log events last 24h",
        f"# TYPE compass_audit_events_24h gauge",
        f"compass_audit_events_24h {audits_24h}",
        f"# HELP compass_region_info Current region",
        f"# TYPE compass_region_info gauge",
        f'compass_region_info{{region="{REGION}"}} 1',
    ]
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse("\n".join(metrics) + "\n", media_type="text/plain; version=0.0.4")


# ---- User self-management (GDPR Art 17/20 · CCPA right to delete/export) ----

@app.delete("/v1/users/me", status_code=200)
def delete_my_account(user_id: str = Depends(auth_user)):
    """Soft-delete user · 30 day retention · cron hard-deletes after."""
    deleted_at = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        try:
            conn.execute("ALTER TABLE users ADD COLUMN deleted_at TEXT")
        except sqlite3.OperationalError:
            pass
        conn.execute("UPDATE users SET deleted_at = ? WHERE user_id = ?",
                     (deleted_at, user_id))
        n_obs = conn.execute("SELECT COUNT(*) FROM observations WHERE user_id = ?",
                             (user_id,)).fetchone()[0]
        n_agents = conn.execute("SELECT COUNT(*) FROM agents WHERE user_id = ?",
                                (user_id,)).fetchone()[0]
        conn.commit()
    write_audit(user_id, "user.delete_request", "user", user_id,
                metadata={"obs_count": n_obs, "agent_count": n_agents})
    return {
        "ok": True, "user_id": user_id, "deleted_at": deleted_at,
        "soft_deleted": True, "hard_delete_after": "30 days",
        "will_be_deleted": {"observations": n_obs, "agents": n_agents},
    }


@app.post("/v1/users/me/cancel-deletion")
def cancel_deletion(user_id: str = Depends(auth_user)):
    """Cancel pending deletion · within 30d window."""
    with db() as conn:
        conn.execute("UPDATE users SET deleted_at = NULL WHERE user_id = ?",
                     (user_id,))
        conn.commit()
    write_audit(user_id, "user.cancel_deletion", "user", user_id)
    return {"ok": True, "user_id": user_id, "deletion_cancelled": True}


@app.get("/v1/users/me/export")
def export_my_data(user_id: str = Depends(auth_user)):
    """GDPR Art 20 · CCPA right to know · all user data as JSON."""
    with db() as conn:
        u_row = conn.execute(
            "SELECT user_id, email, region, plan, created_at, last_login_at FROM users WHERE user_id = ?",
            (user_id,)).fetchone()
        u = dict(u_row) if u_row else {}
        agents = [dict(r) for r in conn.execute(
            "SELECT * FROM agents WHERE user_id = ?", (user_id,)).fetchall()]
        obs = [dict(r) for r in conn.execute(
            "SELECT * FROM observations WHERE user_id = ? ORDER BY ts DESC LIMIT 10000",
            (user_id,)).fetchall()]
        try:
            audits = [dict(r) for r in conn.execute(
                "SELECT * FROM audit_log WHERE user_id = ? ORDER BY ts DESC LIMIT 1000",
                (user_id,)).fetchall()]
        except sqlite3.OperationalError:
            audits = []
    write_audit(user_id, "user.export", "user", user_id,
                metadata={"obs_count": len(obs), "agent_count": len(agents)})
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "schema_version": "v0.9",
        "user": u, "agents": agents,
        "observations": obs, "audit_log": audits,
    }




# ---- A2A Protocol v1 · Envelope Dispatcher ----
@app.post("/a2a/messages")
def a2a_dispatch(envelope: dict):
    """A2A v1 envelope handler · dispatches to REST endpoints.

    Stateless reply: REST is the canonical contract; envelope clients should
    follow `use_endpoint` with their bearer token. Discovery via
    /.well-known/agent.json describes capabilities + auth.
    """
    if envelope.get("protocol") != "a2a/v1":
        return {"status": "err", "error": "unsupported protocol · need a2a/v1"}
    msg_type = envelope.get("type")
    cap_map = {
        "STORE_OBS":             ("/v1/observations",        "POST"),
        "RETRIEVE_MEMORY":       ("/v1/recall",              "GET"),
        "QUERY_PROFILE":         ("/v1/profile",             "GET"),
        "QUERY_DRIFT":           ("/v1/drift_check",         "POST"),
        "DISCOVER_CAPABILITIES": ("/.well-known/agent.json", "GET"),
    }
    if msg_type not in cap_map:
        return {"status": "err", "error": f"unknown type: {msg_type}",
                "valid_types": list(cap_map.keys())}
    ep, method = cap_map[msg_type]
    return {
        "protocol":     "a2a/v1",
        "from":         "compass-memory",
        "to":           envelope.get("from", "?"),
        "ts":           __import__("datetime").datetime.utcnow().isoformat() + "Z",
        "in_reply_to":  envelope.get("msg_id"),
        "type":         "REPLY",
        "status":       "redirect",
        "use_endpoint": ep,
        "use_method":   method,
        "note":         "A2A v1 = REST dispatch · call use_endpoint with bearer token from /v1/auth/oauth/token",
    }


# ---- A2A Protocol v1 · Agent Discovery ----
@app.get("/.well-known/agent.json")
def a2a_well_known():
    """Standard agent discovery endpoint (Anthropic + Google A2A spec).
    Lets any A2A-compatible agent auto-discover capabilities + auth."""
    return {
        "schema_version": "v0.0.1-a2a",
        "agent": {
            "id": "compass.nautilus.social",
            "name": "Nautilus Compass",
            "description": "Cross-agent memory layer · MCP A2A v1.0 (TLS/mTLS, RBAC, rate-limit) · drift-aware (AUC 0.83 held-out) · LongMemEval-S retrieval 0.890/0.978/0.929 vs mem0 +11.6pt (n=500 head-to-head) · LOCOMO 0.644/0.890 (away win) · LongMemEval-M 0.888 · EverMemBench-Dynamic 44.4-47.3% (n=500, 2 runs)",
            "version": "1.0.0",
            "homepage": "https://github.com/chunxiaoxx/nautilus-compass",
            "capabilities": [
                {"name": "STORE_OBS", "endpoint": "/mcp/", "method": "MCP tool: ingest_obs",
                 "description": "Write a single observation (with drift signal) to user memory"},
                {"name": "RETRIEVE_MEMORY", "endpoint": "/mcp/", "method": "MCP tool: recall",
                 "description": "Cross-agent semantic + keyword recall"},
                {"name": "QUERY_PROFILE", "endpoint": "/mcp/", "method": "MCP tool: profile",
                 "description": "User work profile aggregate"},
                {"name": "QUERY_DRIFT", "endpoint": "/mcp/", "method": "MCP tool: drift_check",
                 "description": "AI drift timeline (compass-exclusive feature)"}
            ],
            "auth": {
                "type": "bearer-token",
                "transport": "Authorization: Bearer <token> on https://compass.nautilus.social/mcp/",
                "acquisition": "invitation-only beta - open a GitHub issue at the homepage repo",
                "scopes": ["read:<project>", "write:<project>", "read:*", "write:*"]
            },
            "mcp_alternative": {
                "transport": "streamable-http",
                "server_url": "https://compass.nautilus.social/mcp/",
                "note": "any MCP-compatible client; self-serve signup in progress"
            },
            "documentation": "https://github.com/chunxiaoxx/nautilus-compass#a2a-protocol"
        }
    }


# ---- Init ----

@app.on_event("startup")
def on_startup():
    init_db()
    init_audit_table()
    _start_audit_thread()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("compass_http_v09:app", host="0.0.0.0", port=8765, reload=False)


# ─── A2 · v1.4 BGE direct routes (recall + ingest_obs) · 2026-05-11 ──
_V14_POI_SNAP = {"data": {}, "mtime": None}


def _v14_poi_boost(hits):
    """Rerank recall hits in place by central PoI credit snapshot. Env-gated
    (COMPASS_CLOUD_POI_BOOST=1) · mtime-cached · NEVER raises. Boost is an
    enhancement; recall must never fail because of it. key = project/basename,
    project normalized to encoded_cwd form (mirrors proof/poi_memory_key)."""
    if _v14_os.environ.get("COMPASS_CLOUD_POI_BOOST") != "1" or not hits:
        return hits
    try:
        import json as _bj, math as _bm
        p = _v14_os.environ.get("COMPASS_POI_CREDIT_SNAPSHOT",
                                "/var/lib/compass/poi/poi_credit_snapshot.json")
        st = _V14_POI_SNAP
        if _v14_os.path.exists(p):
            m = _v14_os.path.getmtime(p)
            if m != st.get("mtime"):
                with open(p, encoding="utf-8") as f:
                    loaded = _bj.load(f)
                if isinstance(loaded, dict):
                    st["data"], st["mtime"] = loaded, m
        snap = st.get("data") or {}
        if not snap:
            return hits
        for h in hits:
            proj = (h.get("project") or "").strip()
            if ":" in proj or "\\" in proj:
                proj = proj.replace(":\\", "--").replace(":/", "--").replace("\\", "-").replace("/", "-")
            mem = (h.get("path") or h.get("memory") or "").replace("\\", "/").rsplit("/", 1)[-1]
            cum = snap.get(proj + "/" + mem)
            if cum is None or not _bm.isfinite(cum):
                continue
            boost = max(-0.5, min(1.0, cum * 0.1))
            new = h.get("score", 0.0) * (1.0 + boost)
            if _bm.isfinite(new):
                h["score"] = round(new, 4)
        hits.sort(key=lambda x: -x.get("score", 0.0))
    except Exception:
        pass
    return hits


def _v14_emit_poi_candidate(hits, query, agent_id):
    """Self-contained PoI candidate emission for the v14 recall path.
    One JSONL line per hit -> poi_candidates.jsonl (schema matches
    proof/poi_emitter: ts/kind/actor/project/memory/query_hash/rank/score).
    `project` is derived PER HIT from each hit's own `project` field — under
    scope=user one recall returns hits from DIFFERENT projects, and the daemon
    already tags each hit with its source project. A single query-param project
    (the requester's context) would mislabel cross-project hits. Mirrors the
    local emitter (project from the memory file path).
    No proof import (not on this server path) · no self-cite suppression
    (cited memory files are not local to this cloud host). Never raises."""
    if not hits:
        return 0
    import hashlib as _hl
    from datetime import datetime as _dt, timezone as _tz
    # NOTE default MUST be a systemd ReadWritePaths dir · the service runs with
    # ProtectHome=read-only + ProtectSystem=strict, so /home/ubuntu/compass is
    # read-only · writes there fail silently. /var/lib/compass is RW + persistent.
    cache_dir = _v14_os.environ.get("COMPASS_POI_CACHE_DIR", "/var/lib/compass/poi")
    _v14_os.makedirs(cache_dir, exist_ok=True)
    sidecar = _v14_os.path.join(cache_dir, "poi_candidates.jsonl")
    actor = agent_id or "unknown"
    ts = _dt.now(_tz.utc).isoformat(timespec="seconds")
    q_hash = _hl.sha1((query or "").encode("utf-8")).hexdigest()[:16]
    n = 0
    with open(sidecar, "a", encoding="utf-8") as f:
        for rank, h in enumerate(hits):
            mem = h.get("path") or h.get("memory")
            if not mem:
                continue
            # normalize each hit's own project to encoded_cwd form · mirrors
            # proof/poi_memory_key._normalize_project (inline · no proof import).
            proj = (h.get("project") or "").strip()
            if ":" in proj or "\\" in proj:
                proj = proj.replace(":\\", "--").replace(":/", "--").replace("\\", "-").replace("/", "-")
            f.write(_v14_json.dumps({
                "ts": ts,
                "kind": "candidate",
                "actor": actor,
                "project": proj,
                "memory": mem,
                "query_hash": q_hash,
                "rank": rank,
                "score": round(float(h.get("score", 0.0)), 4),
            }, ensure_ascii=False) + "\n")
            n += 1
    return n



# ── 求焦节流(2026-11-06 · 主脑解剖定谳) ──
# LLM 在工具调用里以 ~55s 频率自发重复同款 recall("what should I focus next?"),
# 问句不在任何代码里(运行时模型自写)。服务端节流=对一切客户端(curl/库/模型)
# 生效:同 (q, agent_id) 10min 内只真算一次,其余回缓存(标 cached)。
_V14_RECALL_CACHE_WINDOW_S = 600
# 多 worker 各持内存字典命中率仅 1/4 → 改共享文件时间戳窗(竞态无害,至多重复算)
def _v14_focus_throttled(q: str, agent_id) -> bool:
    import hashlib, time as _t
    _h = hashlib.md5(f"{q}|{agent_id}".encode()).hexdigest()[:16]
    _f = Path("/tmp") / f"v14_recall_throttle_{_h}"
    try:
        if _t.time() - _f.stat().st_mtime < _V14_RECALL_CACHE_WINDOW_S:
            return True
    except OSError:
        pass
    try:
        _f.touch()
    except OSError:
        pass
    return False


@app.get("/v1/v14/recall")
def v14_recall(
    q: str,
    top_k: int = 5,
    scope: str = "project",
    project: Optional[str] = None,
    agent_id: Optional[str] = None,
    x_tenant_id: Optional[str] = Header(None, alias="X-Tenant-ID"),
    user_id: str = Depends(auth_user),
):
    """BGE-m3 recall; user scope is a union of explicitly mapped projects only."""
    if scope not in ("project", "user"):
        raise HTTPException(400, "scope must be 'project' or 'user'")
    if scope == "user":
        mapped_projects = sorted(_v14_union_projects(user_id))
        if not mapped_projects:
            raise HTTPException(403, "v14 union project mapping unavailable")
    else:
        mapped_projects = [_v14_require_project(user_id, project)]
    effective_agent_id = user_id
    # 线上热修(2026-11-06)求焦节流:同 (q, agent) 10min 内只真算一次。键用已认证身份,
    # 且置于鉴权与项目映射之后——未认证请求碰不到节流缓存。
    if _v14_focus_throttled(q, effective_agent_id):
        return {"ok": True, "throttled": True, "reason": "repeat-query-window",
                "window_s": _V14_RECALL_CACHE_WINDOW_S, "backend": "v1.4-bge-m3"}
    # The daemon's legacy scope=user scans every project on disk. Instead, issue
    # explicit per-project requests inside the authenticated allowlist and merge.
    _h = []
    _ps = []
    _fresh = []
    for mapped_project in mapped_projects:
        req = {
            "action": "recall",
            "query": (q or "")[:2000],
            "top_k": int(top_k),
            "scope": "project",
            "project": mapped_project,
            "agent_type": user_id,
        }
        d = _call_v14_daemon(req, timeout=15.0)
        if not d:
            return {"ok": False, "error": "v14 daemon unreachable · all ports transport-failed",
                    "backend": "v1.4-bge-m3"}
        if not d.get("ok"):
            return {"ok": False,
                    "error": f"{mapped_project}: {d.get('error', 'daemon returned ok=false')}",
                    "backend": "v1.4-bge-m3"}
        for hit in d.get("recall", []):
            hit_project = str(hit.get("project") or "").strip()
            if not hit_project or hit_project == mapped_project:
                _h.append(hit)
        _ps.append(mapped_project)
        _fresh.extend(d.get("fresh_extra", []) or [])
    if scope == "user":
        _h.sort(key=lambda hit: float(hit.get("score") or 0), reverse=True)
        _h = _h[:max(0, int(top_k))]
    try:
        _v14_poi_boost(_h)  # rerank in place by PoI credit snapshot (env-gated)
        if _h and _v14_os.environ.get("COMPASS_NO_POI_CANDIDATE") != "1":
            _v14_emit_poi_candidate(_h, q, effective_agent_id)
    except Exception:
        pass
    _resp = {
        "ok": True,
        "scope": scope,
        "projects_scanned_count": len(_ps),
        "projects_scanned": _ps[:20],
        "hits": _h,
        "fresh_extra": _fresh,
        "backend": "v1.4-bge-m3",
    }
    return _resp


# ─── v14_ingest_obs · session_*.md writer · 2026-05-11 ──────────────
# Previous version forwarded to daemon · daemon has no ingest_obs action.
# Now writes session_*.md directly to ~/.claude/projects/<project>/memory/.
@app.post("/v1/v14/ingest_obs")
def v14_ingest_obs(
    body: dict,
    user_id: str = Depends(auth_user),
):
    """v1.4 ingest observation · writes session_*.md directly.

    Body fields (all str unless noted):
      content (required, ≥10 char)    · main body text
      name (optional, default first 30 chars of content)
      description (optional)
      drift (optional · green/yellow/red · default green)
      thread_id (optional)            · for thread_recall pairing
      thread_role (optional · outbound/inbound/self_note)
      project (required)              · must be mapped to the authenticated user
      tags (optional list[str])
      recall_id (optional)            · self-reported proof-of-recall claim
      cited_snippets (optional list)  · self-reported snippet citations
    """
    import re as _re_v14
    from datetime import datetime as _dt_v14
    from pathlib import Path as _P_v14

    project = _v14_require_project(user_id, (body or {}).get("project"))
    content = (body or {}).get("content", "")
    if not isinstance(content, str) or len(content.strip()) < 10:
        return {"ok": False, "error": "content too short (min 10 chars)"}

    # The only identity and writable-project source is the verified JWT plus
    # COMPASS_V14_PROJECT_MAP. Caller-supplied identity headers cannot authorize writes.
    agent_type = user_id[:60]
    name = ((body or {}).get("name") or content[:30].strip())[:80]
    description = ((body or {}).get("description") or content[:200])[:200]
    drift = (body or {}).get("drift") or "green"
    if drift not in ("green", "yellow", "red"):
        drift = "green"
    thread_id = ((body or {}).get("thread_id") or "").strip()
    thread_role = ((body or {}).get("thread_role") or "").strip()
    if thread_role and thread_role not in ("outbound", "inbound", "self_note"):
        thread_role = "self_note"
    tags = (body or {}).get("tags") or []
    if not isinstance(tags, list):
        tags = []

    # self-reported proof-of-recall (v1.5)
    recall_id = ((body or {}).get("recall_id") or "").strip()
    cited_snippets = (body or {}).get("cited_snippets") or []
    if not isinstance(cited_snippets, list):
        cited_snippets = []
    if recall_id or cited_snippets:
        proof_of_recall = "self_reported_pass" if cited_snippets else "self_reported_no_cite"
    else:
        proof_of_recall = "not_attempted"

    # write session_*.md
    ts = _dt_v14.now().strftime("%Y%m%d-%H%M")
    slug = _re_v14.sub(r"[^\w一-鿿]+", "-", name).strip("-")[:30] or "obs"
    home = _P_v14(_v14_os.path.expanduser("~ubuntu"))
    out_dir = home / ".claude" / "projects" / project / "memory"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return {"ok": False, "error": f"cannot create memory dir: {e}",
                "backend": "v1.4-http-adapter"}

    fname = f"session_{ts}_{slug}.md"
    out_file = out_dir / fname

    tags_yaml = "[]" if not tags else "[" + ", ".join(f'"{t}"' for t in tags) + "]"
    thread_lines = ""
    if thread_id:
        thread_lines = f"\nthread_id: {thread_id}\nthread_role: {thread_role or 'self_note'}"
    proof_lines = f"\nproof_of_recall: {proof_of_recall}"
    if recall_id:
        proof_lines += f"\nrecall_id: {recall_id}"
    if cited_snippets:
        cited_yaml = "[" + ", ".join(f'"{c[:100]}"' for c in cited_snippets[:5]) + "]"
        proof_lines += f"\ncited_snippets: {cited_yaml}"

    md = f"""---
name: {name}
description: {description}
type: discovery
drift: {drift}
agent_type: {agent_type}
ingested_via: v14_http_adapter
tags: {tags_yaml}{thread_lines}{proof_lines}
---

# {name}

{content[:8000]}
"""
    try:
        out_file.write_text(md, encoding="utf-8")
    except Exception as e:
        return {"ok": False, "error": f"write fail: {e}",
                "backend": "v1.4-http-adapter"}

    return {
        "ok": True,
        "session_path": str(out_file),
        "session_name": fname,
        "agent_type": agent_type,
        "proof_of_recall": proof_of_recall,
        "backend": "v1.4-http-adapter",
    }
# ─── end v1.4 routes ───────────────────────────────────────────────

