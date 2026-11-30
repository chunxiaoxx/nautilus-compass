"""Cross-check the numbers in the partner's draft review against the draft itself, their live model
pages and their public query endpoint. Standard library only; reads files only.

Usage:
  python -I mzz_draft_check.py <draft.txt> <models_dir> <endpoint_responses_dir>

Tier 1: arithmetic and wording inside the draft (rate = a/b, a + mismatch + inconclusive = b,
        header counts, ordering, interval sanity, prose numbers vs the main table).
Tier 2: draft vs live model pages and vs the endpoint (matched, total, price, sellers).
Tier 3: provider rows of the draft's sub-tables vs the per-provider lines on the model pages.
"""
import json
import re
import sys

MAIN_ROW = re.compile(r"^\| (.+?) \| ([\d.]+) / ([\d.]+) \| 通过率 ([\d.]+)% · (\d+)/(\d+) 份 \| (\d+) 份 \| (\d+) 家（(\d+) 家） \| (\d+) 家 \|$")
SUB_HEAD = re.compile(r"^#### (.+?)：近 30 天被测 5 份及以上的中转站（(\d+) 家）")
SUB_ROW = re.compile(r"^\| (.+?) \| 通过率 ([\d.]+)% · (\d+)/(\d+) 份 \| (\d+) \| (\d+) \| (\d{4}-\d\d-\d\d) \|$")
PRICE_HEAD = re.compile(r"^#### (.+?) 各渠道中转价")
PRICE_ROW = re.compile(r"^\| (.+?) \| (\d+) \| (.+?) \| (.+?) \|$")
MD_SELLERS = re.compile(r"^- 收录在售中转服务商：(\d+) 家")
MD_REPORTS = re.compile(r"^- 公开验真报告：共 ([\d,]+) 份（近 30 天有效验真 (\d+)/(\d+) 份通过")
MD_PRICE = re.compile(r"^- 官方 API 公开参考价：输入 \$([\d.]+) / per_1m_tokens，输出 \$([\d.]+) / per_1m_tokens")
MD_ROW = re.compile(r"^\| \[([^\]]+)\]\((https://mozhenzhen\.com/providers/[^)]+)\) \| [^|]* \| [^|]* \| [^|]* \| 近 30 天 (\d+)/(\d+) 通过")
PROSE = [
    ("Claude Opus 5.5", r"近 30 天 (\d+) 份报告，通过率 ([\d.]+)%，(\d+) 份身份不符；被测的 (\d+) 个站里，(\d+) 个",
     lambda m: (m["b"], m["rate"], m["miss"], m["tested"], m["bad"])),
    ("Claude Opus 5", r"Claude Opus 5 通过率只有 ([\d.]+)%（(\d+)/(\d+) 份），但主要是「无法判定」多（(\d+) 份），身份不符 (\d+) 份",
     lambda m: (m["rate"], m["a"], m["b"], m["b"] - m["a"] - m["miss"], m["miss"])),
    ("Claude Fable 5.2", r"Claude Fable 5\.2：近 30 天通过率 ([\d.]+)%（(\d+)/(\d+) 份），(\d+) 份身份不符",
     lambda m: (m["rate"], m["a"], m["b"], m["miss"])),
    ("Claude Fable 5.1", r"Claude Fable 5\.1：通过率 ([\d.]+)%（(\d+)/(\d+) 份），(\d+) 份身份不符；被测的 (\d+) 个站里有 (\d+) 个",
     lambda m: (m["rate"], m["a"], m["b"], m["miss"], m["tested"], m["bad"])),
    ("GPT-6.1 Sol", r"GPT-6\.1 Sol 是 ([\d.]+)%（(\d+)/(\d+) 份，被测最多）", lambda m: (m["rate"], m["a"], m["b"])),
    ("GPT-6.1 Terra", r"GPT-6\.1 Terra 是例外：通过率 ([\d.]+)%（(\d+)/(\d+) 份），(\d+) 份身份不符，被测的 (\d+) 个站里 (\d+) 个",
     lambda m: (m["rate"], m["a"], m["b"], m["miss"], m["tested"], m["bad"])),
    ("Gemini bullets", r"Gemini 4 Argon：通过率 ([\d.]+)%（(\d+)/(\d+) 份）；Gemini 4 Carbon：([\d.]+)%（(\d+)/(\d+) 份）；"
                       r"Gemini 4 Hydrogen：([\d.]+)%（(\d+)/(\d+) 份）；Gemini 4 Neon：([\d.]+)%（(\d+)/(\d+) 份）",
     lambda m: tuple(x for name in ("Gemini 4 Argon", "Gemini 4 Carbon", "Gemini 4 Hydrogen", "Gemini 4 Neon")
                     for x in (m[name]["rate"], m[name]["a"], m[name]["b"]))),
]
DISCOUNT = {"折": 1.0, "倍": 10.0}


def discount(text):
    found = re.search(r"([\d.]+) (折|倍)", text)
    return float(found.group(1)) * DISCOUNT[found.group(2)] if found else None


def norm(name):
    return re.sub(r"[\s_｜|·]+", "", name).lower()


class Checker:
    def __init__(self):
        self.checked = 0
        self.failures = []
        self.notes = []

    def expect(self, ok, label):
        self.checked += 1
        if not ok:
            self.failures.append(label)
        return ok

    def note(self, label):
        self.notes.append(label)


def parse_draft(path):
    main, subs, prices, lines = {}, [], [], []
    mode = None
    for line in open(path, "r", encoding="utf-8").read().splitlines():
        lines.append(line)
        row = MAIN_ROW.match(line)
        if row:
            main[row.group(1)] = {"price": (row.group(2), row.group(3)), "rate": float(row.group(4)), "a": int(row.group(5)),
                                  "b": int(row.group(6)), "miss": int(row.group(7)), "tested": int(row.group(8)),
                                  "bad": int(row.group(9)), "sellers": int(row.group(10))}
            continue
        head = SUB_HEAD.match(line)
        if head:
            subs.append({"model": head.group(1), "declared": int(head.group(2)), "rows": []})
            mode = "sub"
            continue
        head = PRICE_HEAD.match(line)
        if head:
            prices.append({"model": head.group(1), "rows": []})
            mode = "price"
            continue
        row = SUB_ROW.match(line)
        if row and mode == "sub":
            subs[-1]["rows"].append({"name": row.group(1), "rate": float(row.group(2)), "a": int(row.group(3)),
                                     "b": int(row.group(4)), "miss": int(row.group(5)), "unknown": int(row.group(6)),
                                     "date": row.group(7)})
            continue
        row = PRICE_ROW.match(line)
        if row and mode == "price" and not line.startswith("| 站方写明"):
            low, high = row.group(4).split(" ～ ")
            prices[-1]["rows"].append({"channel": row.group(1), "count": int(row.group(2)), "median": discount(row.group(3)),
                                       "low": discount(low), "high": discount(high)})
            continue
        if not line.strip() or line.startswith("#"):
            mode = None
    return main, subs, prices, "\n".join(lines)


def parse_model_page(path):
    page = {"rows": []}
    for line in open(path, "r", encoding="utf-8").read().splitlines():
        for key, pattern in (("sellers", MD_SELLERS), ("reports", MD_REPORTS), ("price", MD_PRICE)):
            found = pattern.match(line)
            if found:
                page[key] = found.groups()
        row = MD_ROW.match(line)
        if row:
            page["rows"].append({"name": row.group(1), "url": row.group(2), "a": int(row.group(3)), "b": int(row.group(4))})
    if "reports" in page:
        page["a30"], page["b30"] = int(page["reports"][1]), int(page["reports"][2])
    return page


def tier1(check, main, subs, prices, text):
    for name, m in main.items():
        check.expect(abs(round(m["a"] / m["b"] * 100, 1) - m["rate"]) < 0.051, f"main {name}: rate {m['rate']} vs {m['a']}/{m['b']}")
        check.expect(m["a"] + m["miss"] <= m["b"], f"main {name}: matched + mismatched exceed total")
        check.expect(m["bad"] <= m["tested"], f"main {name}: more flagged sellers than tested sellers")
    for table in subs:
        m = main.get(table["model"])
        check.expect(m is not None, f"sub-table '{table['model']}' has no main-table row")
        check.expect(table["declared"] == len(table["rows"]),
                     f"{table['model']}: header says {table['declared']} sellers, table has {len(table['rows'])} rows")
        rates = [row["rate"] for row in table["rows"]]
        check.expect(rates == sorted(rates, reverse=True), f"{table['model']}: rows not sorted by rate")
        for row in table["rows"]:
            check.expect(row["a"] + row["miss"] + row["unknown"] == row["b"],
                         f"{table['model']} / {row['name']}: {row['a']}+{row['miss']}+{row['unknown']} != {row['b']}")
            check.expect(abs(round(row["a"] / row["b"] * 100, 1) - row["rate"]) < 0.051,
                         f"{table['model']} / {row['name']}: rate {row['rate']} vs {row['a']}/{row['b']}")
            check.expect(row["b"] >= 5, f"{table['model']} / {row['name']}: fewer than 5 reports listed")
        if m:
            check.expect(sum(row["b"] for row in table["rows"]) <= m["b"], f"{table['model']}: listed reports exceed model total")
            check.expect(sum(row["miss"] for row in table["rows"]) <= m["miss"], f"{table['model']}: listed mismatches exceed model total")
            check.expect(sum(1 for row in table["rows"] if row["miss"]) <= m["bad"], f"{table['model']}: more flagged listed sellers than model total")
    for table in prices:
        for row in table["rows"]:
            check.expect(row["count"] >= 20, f"{table['model']} / {row['channel']}: only {row['count']} quotes listed")
            check.expect(None not in (row["low"], row["median"], row["high"]) and row["low"] <= row["median"] <= row["high"],
                         f"{table['model']} / {row['channel']}: median outside the middle-half interval")
    for name, pattern, expected in PROSE:
        found = re.search(pattern, text)
        if check.expect(found is not None, f"prose pattern not found for {name}"):
            values = tuple(float(v) if "." in v else int(v) for v in found.groups())
            target = expected(main) if name == "Gemini bullets" else expected(main[name])
            check.expect(values == target, f"prose {name}: {values} vs main table {target}")


def tier2(check, main, models_dir, mcp_dir):
    print("\nTier 2 — draft vs live model page vs endpoint (both fetched after the draft was mailed)")
    print(f"{'model':<17}{'matched d/p/e':<22}{'total d/p/e':<22}{'sellers d/p/e':<24}official price draft | page | endpoint")
    live = {}
    for index, (name, m) in enumerate(main.items(), 1):
        response = json.load(open(f"{mcp_dir}/call_{index}_compare_model_prices.json", "r", encoding="utf-8"))
        data = response["messages"][-1]["result"]["structuredContent"]
        slug = data["source_url"].rsplit("/", 1)[-1]
        page = parse_model_page(f"{models_dir}/{slug}.md")
        live[name] = {"slug": slug, "page": page, "api": data}
        sellers = int(page["sellers"][0]) if "sellers" in page else None
        api_price = (float(data["model"]["official_input"]), float(data["model"]["official_output"]))
        page_price = (float(page["price"][0]), float(page["price"][1])) if "price" in page else None
        draft_price = (float(m["price"][0]), float(m["price"][1]))
        print(f"{name:<17}{str((m['a'], page.get('a30'), data['model_passed'])):<22}{str((m['b'], page.get('b30'), data['model_rated'])):<22}"
              f"{str((m['sellers'], sellers, data['sellers_with_price'])):<24}{draft_price} | {page_price} | {api_price}")
        check.expect((page.get("a30"), page.get("b30")) == (data["model_passed"], data["model_rated"]),
                     f"{name}: model page {page.get('a30')}/{page.get('b30')} disagrees with endpoint {data['model_passed']}/{data['model_rated']}")
        check.expect(draft_price == page_price == api_price, f"{name}: official price differs between draft, page and endpoint")
        check.expect(data["model_passed"] >= m["a"] and data["model_rated"] >= m["b"],
                     f"{name}: live counts are lower than the draft (matched {m['a']}→{data['model_passed']}, total {m['b']}→{data['model_rated']})")
        check.expect(abs(data["sellers_with_price"] - sellers) <= 0.02 * sellers,
                     f"{name}: sellers differ between model page {sellers} and endpoint {data['sellers_with_price']}")
        if (data["model_rated"] - m["b"]) >= 10:
            check.note(f"{name}: total reports {m['b']} in the draft → {data['model_rated']} live (+{data['model_rated'] - m['b']} the same day)")
    return live


def candidates_for(page, name):
    domain = re.search(r"（([^）]+)）", name)
    rows = [row for row in page["rows"] if norm(row["name"]) == norm(name)]
    if domain:
        rows = [row for row in page["rows"] if domain.group(1).replace(".", "-") in row["url"]]
    return rows


def tier3(check, subs, live):
    print("\nTier 3 — provider rows of the draft's sub-tables vs the lines visible on the model pages")
    compared = agree = newer = 0
    for table in subs:
        page = live[table["model"]]["page"]
        for row in table["rows"]:
            options = candidates_for(page, row["name"])
            distinct = sorted({(option["a"], option["b"]) for option in options})
            if not distinct:
                continue
            compared += 1
            if (row["a"], row["b"]) in distinct:
                agree += 1
                state = "same"
            elif all(a >= row["a"] and b >= row["b"] and a <= row["a"] + (b - row["b"]) for a, b in distinct):
                newer += 1
                state = "newer"
            else:
                state = "DIFF"
                check.expect(False, f"{table['model']} / {row['name']}: draft {row['a']}/{row['b']}, page {distinct}")
            if len(distinct) > 1:
                check.note(f"ambiguous name {row['name']} on {table['model']} page: {distinct}")
            print(f"  {state:<6}{table['model']:<17}{row['name'][:28]:<30}draft {row['a']}/{row['b']:<4}page {distinct}")
    listed = sum(len(table["rows"]) for table in subs)
    print(f"  provider rows in the draft: {listed}; found on the model pages: {compared} "
          f"(identical {agree}, only newer reports added {newer}); not visible on the pages: {listed - compared}")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 4:
        print(__doc__)
        return 2
    main_table, subs, prices, text = parse_draft(argv[1])
    check = Checker()
    print(f"Tier 1 — inside the draft: {len(main_table)} models, {sum(len(t['rows']) for t in subs)} provider rows in {len(subs)} tables, "
          f"{sum(len(t['rows']) for t in prices)} channel-price rows")
    tier1(check, main_table, subs, prices, text)
    live = tier2(check, main_table, argv[2], argv[3])
    tier3(check, subs, live)
    print(f"\nchecked {check.checked} statements, failures {len(check.failures)}")
    for failure in check.failures:
        print("  FAIL", failure)
    for note in check.notes:
        print("  NOTE", note)
    return 1 if check.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
