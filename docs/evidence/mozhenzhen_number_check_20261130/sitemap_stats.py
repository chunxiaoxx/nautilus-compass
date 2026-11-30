"""Count report and provider pages listed in downloaded sitemap files. Standard library only.

Usage: python -I sitemap_stats.py <reports_prefix> <count> <providers_prefix> <count>
Prints unique URL counts, unique report IDs, per-month counts and the date range.
"""
import re
import sys
import xml.etree.ElementTree as ElementTree
from collections import Counter

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def locs(path):
    root = ElementTree.parse(path).getroot()
    return [element.text for element in root.iter(NS + "loc") if element.text]


def describe(label, urls, with_dates):
    print(f"== {label}: {len(urls)} entries, {len(set(urls))} unique")
    if not with_dates:
        return
    per_id = {}
    languages = {}
    for url in urls:
        per_id[url.rstrip("/").rsplit("/", 1)[-1]] = per_id.get(url.rstrip("/").rsplit("/", 1)[-1], 0) + 1
        prefix = url.split("://", 1)[1].split("/reports/", 1)[0]
        languages[prefix] = languages.get(prefix, 0) + 1
    dated = sorted(i for i in per_id if re.fullmatch(r"MZZR\d{14}[0-9A-F]{6}", i))
    other = sorted(i for i in per_id if i not in set(dated))
    print(f"   unique report ids: {len(per_id)}; timestamp-style: {len(dated)}; other style: {len(other)} e.g. {other[:2]}")
    print(f"   urls per report id: {sorted(Counter(per_id.values()).items())}; url prefixes: {dict(sorted(languages.items(), key=lambda kv: -kv[1])[:6])}")
    months = {}
    for item in dated:
        months[item[4:10]] = months.get(item[4:10], 0) + 1
    for month in sorted(months):
        print(f"   {month}: {months[month]:>6}")
    if dated:
        print(f"   timestamp-style id range: {dated[0][4:18]} .. {dated[-1][4:18]}")
        per_day = Counter(item[4:12] for item in dated)
        last_days = sorted(per_day)[-9:]
        print("   reports per day, last 9 days: " + ", ".join(f"{day[4:]}={per_day[day]}" for day in last_days))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 5:
        print(__doc__)
        return 2
    reports, providers = [], []
    for index in range(int(argv[2])):
        reports += locs(f"{argv[1]}{index}.html")
    for index in range(int(argv[4])):
        providers += locs(f"{argv[3]}{index}.html")
    describe("report pages", reports, True)
    describe("provider pages", providers, False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
