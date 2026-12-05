"""One-off change to the compass nginx site on the cloud host: the MCP entrance keeps the Mac mini as the
preferred upstream and falls back to this host's own MCP service when the Mac cannot be reached.
Run as root on the cloud host. Idempotent: refuses to run twice. Never touches anything but the lines named here.
"""
import os
import subprocess
import sys

SITE = "/etc/nginx/sites-enabled/compass"
BACKUP = "/etc/nginx/compass.bak-20261205-mcp-failover"
OLD = "        proxy_pass http://100.84.23.45:8097/mcp/;\n"
NEW = ("        proxy_pass http://compass_mcp_entrance/mcp/;\n"
       "        proxy_connect_timeout 3s;\n"
       "        proxy_next_upstream error timeout non_idempotent;\n")
HEAD = """# 2026-12-05 · MCP 入口主备:优先 Mac mini(记忆主库);Mac 连不上时(关机或离线)转到本机的 MCP 服务
# (127.0.0.1:8097,同一份令牌库、同一个云端 BGE daemon)。本机那份记忆里没有 Mac 与笔记本近两个月的记忆,
# 所以回落期间查这些记忆会返回空。回滚:cp /etc/nginx/compass.bak-20261205-mcp-failover /etc/nginx/sites-enabled/compass && nginx -t && systemctl reload nginx
upstream compass_mcp_entrance {
    server 100.84.23.45:8097 max_fails=1 fail_timeout=30s;
    server 127.0.0.1:8097 backup;
}

"""


def main():
    text = open(SITE, encoding="utf-8").read()
    if "compass_mcp_entrance" in text:
        print("already changed; nothing to do")
        return 0
    if text.count(OLD) != 2 or not text.startswith("server {"):
        print("unexpected site file shape; aborting without changes")
        return 3
    if os.path.exists(BACKUP):
        print("backup already exists; aborting without changes")
        return 3
    subprocess.run(["cp", "-p", SITE, BACKUP], check=True)
    open(SITE, "w", encoding="utf-8").write(HEAD + text.replace(OLD, NEW))
    test = subprocess.run(["nginx", "-t"], capture_output=True, text=True)
    if test.returncode != 0:
        subprocess.run(["cp", "-p", BACKUP, SITE], check=True)
        print("nginx -t failed; restored the backup:", test.stderr.strip()[-200:])
        return 4
    subprocess.run(["systemctl", "reload", "nginx"], check=True)
    print("changed, nginx -t ok, reloaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
