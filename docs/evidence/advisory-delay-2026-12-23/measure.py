"""How long after a project publishes a security advisory does GitHub's database list it?

Needs an authenticated `gh`. Reads advisory metadata only: ids, dates, severity, package.
    python3 measure.py 2026-10-01 > data.json
"""
import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime


def gh(path, jq, paginate=False):
    command = ["gh", "api", *(["--paginate"] if paginate else []), path, "--jq", jq]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    return result.stdout if result.returncode == 0 else None


def day(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def listed(ecosystem, since):
    fields = "{id:.ghsa_id,cve:.cve_id,severity,package:.vulnerabilities[0].package.name," \
             "reviewed:.github_reviewed_at,project_url:.repository_advisory_url}"
    out = gh(f"advisories?ecosystem={ecosystem}&published=%3E{since}&type=reviewed&per_page=100",
             f'.[]|select(.severity=="critical" or .severity=="high")|{fields}', paginate=True)
    if not out:
        sys.exit(f"no advisories read for {ecosystem}")
    return [dict(json.loads(line), ecosystem=ecosystem) for line in out.splitlines()]


def project_date(row):
    out = gh(row["project_url"].replace("https://api.github.com/", ""), ".published_at")
    return (out or "").strip() or None


def summary(rows):
    delays = sorted(row["delay_days"] for row in rows)
    return {"advisories": len(delays), "median_days": round(statistics.median(delays), 1),
            "within_1_day": sum(d < 1 for d in delays), "over_7_days": sum(d > 7 for d in delays),
            "over_30_days": sum(d > 30 for d in delays), "longest_days": round(delays[-1])}


since = sys.argv[1]
report = {"measured": datetime.now().astimezone().isoformat(timespec="seconds"), "since": since,
          "summary": {}, "left_out": {}, "rows": []}
for ecosystem in ("npm", "composer"):
    every = listed(ecosystem, since)
    rows = [row for row in every if row["project_url"]]
    with ThreadPoolExecutor(8) as pool:
        for row, published in zip(rows, pool.map(project_date, rows)):
            row["project_published"] = published
    dated = [row for row in rows if row["project_published"]]
    for row in dated:
        delay = day(row["reviewed"]) - day(row["project_published"])
        row["delay_days"] = round(delay.total_seconds() / 86400, 2)
    report["summary"][ecosystem] = summary(dated)
    report["left_out"][ecosystem] = {"no_project_advisory": len(every) - len(rows),
                                     "project_date_unreadable": len(rows) - len(dated)}
    report["rows"] += dated
print(json.dumps(report, indent=1))
