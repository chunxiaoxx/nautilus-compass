"""Recompute the percentages in the partner's published verification statistics. Standard library only.

Usage: python -I mzz_table_check.py <verification-methodology.md>
Prints every statement that carries counts, the recomputed value and PASS/FAIL. Read-only.
"""
import re
import sys

MODEL_ROW = re.compile(r"^\|\s*\*\*(.+?)\*\*\s*\|\s*\*\*([\d.]+)%\*\*\s*·\s*`([\d,]+)/([\d,]+)\s*份`\s*\|\s*([\d,]+)\s*\|\s*([\d,]+)\s*\|")
SHARE_ROW = re.compile(r"^\|\s*(.+?)\s*\|\s*\*\*([\d,]+)\*\*\s*\|\s*\**([\d.]+)%\**\s*`?\(?`?([\d,]+)/([\d,]+)")
TOTAL_ROW = re.compile(r"^\|\s*(Total public|Last 30 days)[^|]*\|\s*\*\*([\d,]+)\*\*")


def number(text):
    return int(text.replace(",", ""))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], "r", encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    checked = failures = 0
    totals, parts = {}, {"era": {}, "month": {}, "relays": {}}

    def report(ok, label):
        nonlocal checked, failures
        checked += 1
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}")

    section = "macro"
    for line in lines:
        if line.startswith("## 4."):
            section = "models"
        total = TOTAL_ROW.match(line)
        if total:
            totals["era" if total.group(1) == "Total public" else "month"] = number(total.group(2))
            continue
        model = MODEL_ROW.match(line)
        if model and section == "models":
            name, pct, hit, total, miss, unknown = model.groups()
            hit, total, miss, unknown = map(number, (hit, total, miss, unknown))
            ok_sum = hit + miss + unknown == total
            ok_pct = abs(round(hit / total * 100, 1) - float(pct)) < 0.051
            report(ok_sum and ok_pct, f"{name:<22} {hit}+{miss}+{unknown}={hit + miss + unknown} vs total {total} | stated {pct}% "
                                    f"recomputed {hit / total * 100:.1f}%")
            continue
        share = SHARE_ROW.match(line)
        if share and section == "macro":
            label, count, pct, num, den = share.groups()
            count, num, den = map(number, (count, num, den))
            report(num == count and abs(round(num / den * 100, 1) - float(pct)) < 0.051,
                   f"{label.strip('— ')[:60]:<60} {num}/{den} = {num / den * 100:.1f}% (stated {pct}%)")
            if "Last 30 days" in label:
                key, name = "month", "matched" if "Identity Matched" in label else "mismatched"
            elif "Relays" in label:
                key = "relays"
                name = "clean" if "0** mismatch" in label else ("dirty" if "≥ 1 mismatch" in label else "heavy")
            else:
                key = "era"
                name = {"Identity Matched": "matched", "Identity Mismatched": "mismatched"}.get(
                    label.split("/")[0].strip("— "), "inconclusive")
            parts[key][name] = num
    print()
    era, month, relays = parts["era"], parts["month"], parts["relays"]
    era_sum = era.get("matched", 0) + era.get("mismatched", 0) + era.get("inconclusive", 0)
    report(era_sum == totals["era"], f"era: matched + mismatched + inconclusive = {era_sum} vs stated {totals['era']}")
    for name in ("matched", "mismatched", "inconclusive"):
        share = round(era.get(name, 0) / totals["era"] * 100, 1)
        report(abs(share - {"matched": 64.1, "mismatched": 28.6, "inconclusive": 7.3}[name]) < 0.051,
               f"era: {name} share {share}% (stated {dict(matched=64.1, mismatched=28.6, inconclusive=7.3)[name]}%)")
    month_rest = totals["month"] - month.get("matched", 0) - month.get("mismatched", 0)
    print(f"NOTE  month: matched {month.get('matched', 0)} + mismatched {month.get('mismatched', 0)} leaves "
          f"{month_rest} of {totals['month']} not classified in the table (inconclusive is not listed for this window)")
    for name, stated in (("matched", 68.1), ("mismatched", 24.9)):
        share = round(month.get(name, 0) / totals["month"] * 100, 1)
        report(abs(share - stated) < 0.051, f"month: {name} share {share}% (stated {stated}%)")
    report(relays.get("clean", 0) + relays.get("dirty", 0) == 335,
           f"relays: zero-mismatch {relays.get('clean', 0)} + any-mismatch {relays.get('dirty', 0)} vs stated 335")
    report(relays.get("heavy", 0) <= relays.get("dirty", 0),
           f"relays: at-least-half-mismatch {relays.get('heavy', 0)} is a subset of any-mismatch {relays.get('dirty', 0)}")
    print(f"\nchecked {checked} statements, failures {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
