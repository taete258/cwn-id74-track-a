"""Playwright JSON report -> Markdown table rows (one per TC) for TEST-REPORT.md / BUG-HUNT.md.

usage: python3 report.py <run.json> [gif_dir_rel]
"""
import json
import re
import sys

ANSI = re.compile(r'\x1b\[[0-9;]*m')

run = json.load(open(sys.argv[1]))
gif = sys.argv[2] if len(sys.argv) > 2 else None
rows, stats = [], {"passed": 0, "failed": 0}


def walk(suite):
    for s in suite.get("suites", []):
        walk(s)
    for spec in suite.get("specs", []):
        for t in spec["tests"]:
            r = t["results"][-1]
            tc = spec["title"].split(" ")[0]
            ok = r["status"] == "passed"
            stats["passed" if ok else "failed"] += 1
            lines = [ANSI.sub("", l).strip() for l in (r.get("error") or {}).get("message", "").splitlines()]
            exp = next((l for l in lines if l.startswith("Expected")), "")
            rec = next((l for l in lines if l.startswith("Received")), "")
            err = f"{exp} · {rec}" if exp else next((l for l in lines if l), "")
            err = err[:160].replace("|", "\\|")
            title = " ".join(spec["title"].split(" ")[1:]).replace("|", "\\|")
            cells = [f"`{tc}`", title, "ผ่าน" if ok else "**ไม่ผ่าน**", f"{r['duration'] / 1000:.1f}"]
            if gif:
                cells.append(f"[{tc}.gif]({gif}/{tc}.gif)")
            cells.append(err)
            rows.append("| " + " | ".join(cells) + " |")


for s in run["suites"]:
    walk(s)
print("\n".join(rows))
print(f"\n<!-- passed={stats['passed']} failed={stats['failed']} total={stats['passed'] + stats['failed']} -->")
