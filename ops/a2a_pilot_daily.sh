#!/usr/bin/env bash
# A2A 联合只读试点(google-agentic-commerce/a2a-x402#198):每日一次只读核验,第二周起加 ed25519 签名回执。
# 窗口 2026-12-07 至 2026-12-20(含);窗口外直接退出,不向对方网关发任何请求。
# 只调用 settlement.account 与 settlement.ledger(核验程序里有硬白名单),绝不写。
# 12/14 起每个证据包配一份签名回执;签名或验签失败以非零退出,让日志看得见。核验有失败项时证据包照样签名
# (承诺是"失败照发"),退出码保留核验程序的 1。
# 正本在仓库;云端副本由 crontab 每日 08:30 调用。下面的路径可用环境变量覆盖,供离线演练与测试使用。
set -u
TODAY=${A2A_TODAY:-$(date +%F)}
if [[ "$TODAY" < "2026-12-07" || "$TODAY" > "2026-12-20" ]]; then
  echo "$(date '+%F %T') outside pilot window (2026-12-07..2026-12-20), skip"
  exit 0
fi
PYTHON=${A2A_PYTHON:-/usr/bin/python3}
OPS_DIR=${A2A_OPS_DIR:-/home/ubuntu/compass-ops}
OUT_DIR=${A2A_OUT_DIR:-/home/ubuntu/compass-evidence/a2a_pilot}
KEY_FILE=${A2A_RECEIPT_KEY:-"$HOME/.config/compass/a2a_pilot_ed25519_private.pem"}
mkdir -p "$OUT_DIR"
BUNDLE="$OUT_DIR/a2a_readonly_${TODAY}.json"
# 12/6 起:把维护者 12/1 公布的参考摘要交给核验程序比对——只说明条目没变,摘要重算仍独立。文件不在时核验程序记一条"无法比对",其余照跑。
REFERENCE=${A2A_REFERENCE:-$OPS_DIR/a2a_pilot_reference_digests.json}
"$PYTHON" "$OPS_DIR/a2a_readonly_check.py" --out "$BUNDLE" --reference "$REFERENCE"
CHECK_RC=$?
if [[ "$TODAY" < "2026-12-14" ]]; then
  exit "$CHECK_RC"
fi
RECEIPT="$OUT_DIR/a2a_pilot_receipt_${TODAY//-/}.json"
if ! "$PYTHON" "$OPS_DIR/a2a_receipt.py" sign --bundle "$BUNDLE" --key "$KEY_FILE" --out "$RECEIPT"; then
  echo "$(date '+%F %T') receipt signing failed for $BUNDLE" >&2
  exit 2
fi
if ! "$PYTHON" "$OPS_DIR/a2a_receipt.py" verify --receipt "$RECEIPT" --bundle "$BUNDLE" \
     --key "$OPS_DIR/a2a_pilot_ed25519_public.json"; then
  echo "$(date '+%F %T') receipt does not verify for $BUNDLE" >&2
  exit 2
fi
exit "$CHECK_RC"
