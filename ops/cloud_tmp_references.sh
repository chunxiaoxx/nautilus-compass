#!/usr/bin/env bash
# Collect the /tmp entries that are in use or referenced, for ops/cloud_tmp_quarantine.py (2026-12-24).
# Read-only. Writes four files into the folder given as $1, one top-level /tmp name per line:
#   used.txt        named by any process: working directory, executable, root, open file descriptors, command line, memory map
#   referenced.txt  named in systemd units (system and user), cron, tmpfiles, fstab, environment, container mounts
#   mounts.txt      contain a mount point
#   sockets.txt     hold a live unix socket
# usage (on the cloud box, from ~/nautilus-compass): sudo -n bash ops/cloud_tmp_references.sh /tmp/compass-q
set -u
OUT="${1:?usage: cloud_tmp_references.sh <outdir>}"
umask 022
mkdir -p "$OUT"
{
  for p in /proc/[0-9]*; do
    readlink "$p/cwd" "$p/exe" "$p/root" 2>/dev/null
    ls -l "$p/fd" 2>/dev/null | awk '{print $NF}'
    { tr '\0' ' ' < "$p/cmdline" 2>/dev/null; echo; } 2>/dev/null      # processes exit while we look: not an error
    cat "$p/maps" 2>/dev/null
  done | grep -oE '/tmp/[^/ ":]+' | sort -u > "$OUT/used.raw"
  {
    grep -rhoE '/tmp/[A-Za-z0-9._+-]+' /etc/systemd/system /etc/cron.d /etc/cron.daily /etc/cron.hourly /etc/cron.weekly \
      /etc/tmpfiles.d /usr/lib/tmpfiles.d /etc/fstab /etc/environment /var/spool/cron /home/*/.config/systemd/user 2>/dev/null
    docker ps -q 2>/dev/null | xargs -r docker inspect --format '{{range .Mounts}}{{.Source}}{{"\n"}}{{end}}' 2>/dev/null \
      | grep -oE '^/tmp/[A-Za-z0-9._+-]+'
  } | sort -u > "$OUT/referenced.raw"
  findmnt -rn -o TARGET 2>/dev/null | grep -oE '^/tmp/[^/]+' | sort -u > "$OUT/mounts.raw"
  awk '$7 ~ /^\/tmp\// {print $7}' /proc/net/unix 2>/dev/null | sort -u > "$OUT/sockets.raw"
}
for kind in used referenced mounts sockets; do
  sed -E 's#^/tmp/([^/]+).*#\1#' "$OUT/$kind.raw" | grep -v '^$' | sort -u > "$OUT/$kind.txt"
  rm -f "$OUT/$kind.raw"
done
wc -l "$OUT"/*.txt
