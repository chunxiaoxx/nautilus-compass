"""Extract visible text or links from downloaded HTML files. Standard library only.

Usage:
  python -I html_text_extract.py text <max_lines> <file.html>...
  python -I html_text_extract.py links <max_links> <file.html>...
  python -I html_text_extract.py grep <term> <file.html>...      (2 lines of context)
"""
import re
import sys
from html.parser import HTMLParser

SKIP = {"script", "style", "noscript", "template", "svg"}
BLOCK = {
    "p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section",
    "article", "header", "footer", "td", "th", "ul", "ol", "table", "blockquote",
    "pre", "dd", "dt", "figcaption", "summary", "details",
}
META_NAMES = {
    "description", "keywords", "og:title", "og:description", "og:url",
    "article:published_time", "article:modified_time",
}


class Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.parts = []
        self.links = []
        self.metas = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in BLOCK:
            self.parts.append("\n")
        if tag == "a":
            self.links.extend(v for k, v in attrs if k == "href")
        if tag == "meta":
            data = dict(attrs)
            name = data.get("name") or data.get("property")
            if name in META_NAMES:
                self.metas.append((name, data.get("content", "")))

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip_depth:
            self.skip_depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if not self.skip_depth:
            self.parts.append(data)


def parse(path):
    parser = Extractor()
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        parser.feed(handle.read())
    lines = [re.sub(r"[ \t　\xa0]+", " ", line).strip() for line in "".join(parser.parts).splitlines()]
    return parser, [line for line in lines if line]


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) < 3:
        print(__doc__)
        return 2
    mode = argv[1]
    for path in argv[3:] if mode != "grep" else argv[4:]:
        parser, lines = parse(path)
        print(f"===== {path}  ({len(lines)} text lines, {len(parser.links)} links)")
        print(f"[title] {parser.title.strip()}")
        for name, content in parser.metas:
            print(f"[meta {name}] {content}")
        if mode == "text":
            limit = int(argv[2])
            for index, line in enumerate(lines[:limit], 1):
                print(f"{index:>4} {line[:400]}")
            if len(lines) > limit:
                print(f"... {len(lines) - limit} more lines")
        elif mode == "links":
            seen = []
            for link in parser.links:
                if link not in seen:
                    seen.append(link)
            for link in seen[: int(argv[2])]:
                print(f"  {link}")
        elif mode == "grep":
            needle = argv[2].lower()
            hit = [i for i, line in enumerate(lines) if needle in line.lower()]
            print(f"[grep '{argv[2]}'] {len(hit)} hit(s)")
            shown = set()
            for i in hit:
                for j in range(max(0, i - 2), min(len(lines), i + 3)):
                    if j not in shown:
                        shown.add(j)
                        print(f"{j + 1:>4}{'>' if j == i else ' '} {lines[j][:400]}")
                print("     ---")
        else:
            print(f"unknown mode {mode}")
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
