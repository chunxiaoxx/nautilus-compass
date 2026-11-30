"""Compare the pass rates in the draft's provider tables with the rates shown in the seller list on each
model's live HTML page (the page lists up to 60 sellers). Standard library only; reads files only.

Usage:
  python -I mzz_model_sellers.py <draft.txt> <models_dir> <endpoint_responses_dir>

The endpoint responses are the files written by mzz_mcp_probe.py for the 13 `compare_model_prices`
calls; their `source_url` gives each model's slug, which names the saved HTML page.
Pass rates move as new reports arrive, so a differing rate is reported as "changed", not as an error.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import html_text_extract  # noqa: E402  (own helper, same directory)
import mzz_draft_check  # noqa: E402  (own helper, same directory)

SELLER_START = re.compile(r"^(.*?)(\d+) 条公开线路")
RATE = re.compile(r"^通过率 ([\d.]+)% · (\d+) 份")
REPORTS_ONLY = re.compile(r"^(\d+) 份报告")


def sellers_on_page(path):
    """Provider display name -> list of the pass rates shown for it on the page (None when only a report count is shown)."""
    found, current = {}, None
    for line in html_text_extract.parse(path)[1]:
        start = SELLER_START.match(line)
        if start:
            current = mzz_draft_check.norm(start.group(1))
            found.setdefault(current, [])
            continue
        if current:
            rate, only = RATE.match(line), REPORTS_ONLY.match(line)
            if rate or only:
                found[current].append(float(rate.group(1)) if rate else None)
                current = None
    return found


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 4:
        print(__doc__)
        return 2
    main_table, subs, _, _ = mzz_draft_check.parse_draft(argv[1])
    pages = {}
    for index, name in enumerate(main_table, 1):
        response_path = os.path.join(argv[3], f"call_{index}_compare_model_prices.json")
        if not os.path.exists(response_path):
            continue
        data = json.load(open(response_path, "r", encoding="utf-8"))
        slug = data["messages"][-1]["result"]["structuredContent"]["source_url"].rsplit("/", 1)[-1]
        path = os.path.join(argv[2], f"{slug}.html")
        if os.path.exists(path):
            pages[name] = sellers_on_page(path)
    total = seen = same = changed = 0
    for table in subs:
        page = pages.get(table["model"], {})
        for row in table["rows"]:
            total += 1
            rates = page.get(mzz_draft_check.norm(row["name"]))
            if not rates:
                continue
            seen += 1
            domain = re.search(r"（([^）]+)）", row["name"])
            if len(rates) > 1 and not domain:
                print(f"  ambiguous  {table['model']:<17}{row['name'][:26]:<28}draft {row['rate']}%  page {rates}")
                continue
            rate = rates[0]
            if rate == row["rate"]:
                same += 1
            elif rate is not None:
                changed += 1
            state = "same" if rate == row["rate"] else ("changed" if rate is not None else "no rate on page")
            print(f"  {state:<13}{table['model']:<17}{row['name'][:26]:<28}draft {row['rate']}% ({row['a']}/{row['b']})  page {rate}%")
    print(f"\nprovider rows in the draft: {total}; visible in the model pages' seller lists: {seen} "
          f"(same rate {same}, rate moved since the draft {changed}); not visible: {total - seen}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
