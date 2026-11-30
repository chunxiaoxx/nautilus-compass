"""Compare the advisory text stored on GitHub with the text that was emailed to the reporter for approval.

Usage: python -I advisory_text_check.py <ghsa_record.json> <reporter_thread.txt>
Exit 0 when the two texts are the same after whitespace normalisation.
"""
import json
import re
import sys

MARKER = "---------------- advisory text (draft, not yet published) ----------------"


def normalise(lines):
    """Drop blank lines, collapse whitespace, remove Markdown heading marks, code backticks and the double quotes
    around code-formatted tokens (the email was plain text and kept those quotes)."""
    return [re.sub(r"\s+", " ", line).strip().lstrip("#").strip().replace("**", "").replace("`", "").replace('"', "")
            for line in lines if line.strip()]


def emailed(path):
    lines = open(path, "r", encoding="utf-8").read().splitlines()
    start = next(i for i, line in enumerate(lines) if MARKER in line)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("=====")), len(lines))
    return normalise(lines[start + 1:end])


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    record = json.load(open(argv[1], "r", encoding="utf-8"))
    stored = normalise(record["description"].splitlines())
    approved = emailed(argv[2])
    same = stored == approved
    print(f"stored lines {len(stored)}, emailed lines {len(approved)}, identical after normalisation: {same}")
    if not same:
        for index, (a, b) in enumerate(zip(stored, approved)):
            if a != b:
                print(f"first difference at line {index + 1}:\n  stored:   {a[:200]}\n  emailed:  {b[:200]}")
                break
        else:
            print("one text is a prefix of the other; extra lines start at", min(len(stored), len(approved)) + 1)
    print("state:", record["state"], "| cve_id:", record["cve_id"], "| severity:", record["severity"],
          "| cvss:", record.get("cvss"), "| cwes:", [c.get("cwe_id") for c in record.get("cwes") or []],
          "| credits:", [(c.get("type"), (c.get("user") or {}).get("login")) for c in record.get("credits") or []],
          "| vulnerabilities:", [(v["package"]["name"], v["vulnerable_version_range"], v["patched_versions"],
                                  [c.get("cwe_id") for c in v.get("cwes") or []]) for v in record.get("vulnerabilities") or []])
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
