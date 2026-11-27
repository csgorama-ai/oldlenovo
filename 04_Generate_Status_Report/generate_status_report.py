"""
Script 4 — Generate an HTML status report from the recruitment SQLite database.

Covers search-date coverage, email queue (pending/sent/failed), processed HTML
files, and LinkedIn scrape days. Opens the report in Microsoft Edge by default.
"""

from __future__ import annotations

import argparse
import html
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(ROOT))

from shared.common import (  # noqa: E402
    DATA_DIR,
    connect_db,
    find_edge_path,
    now_iso,
    pending_count,
    sent_count,
    uncovered_dates,
    window_dates,
)

REPORTS_DIR = DATA_DIR / "reports"


def esc(value) -> str:
    if value is None:
        return ""
    return html.escape(str(value))


def trunc(value, n: int = 80) -> str:
    s = "" if value is None else str(value)
    s = " ".join(s.split())
    if len(s) <= n:
        return s
    return s[: n - 1] + "…"


def rows_to_table(headers: list[str], rows: list[list], empty: str = "No rows.") -> str:
    if not rows:
        return f'<p class="empty">{esc(empty)}</p>'
    thead = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = []
    for row in rows:
        tds = "".join(f"<td>{cell}</td>" for cell in row)
        body.append(f"<tr>{tds}</tr>")
    return (
        '<div class="table-wrap"><table>'
        f"<thead><tr>{thead}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table></div>"
    )


def status_badge(status: str) -> str:
    s = (status or "").lower()
    return f'<span class="badge badge-{esc(s)}">{esc(status)}</span>'


def build_report(conn) -> str:
    today = date.today()
    generated = now_iso()
    window = window_dates(today)
    uncovered = uncovered_dates(conn, today)
    covered = [d for d in window if d not in uncovered]

    # --- Summary counts ---
    email_by_status = {
        r["status"]: r["c"]
        for r in conn.execute(
            "SELECT status, COUNT(*) AS c FROM email_queue GROUP BY status"
        )
    }
    email_by_source = list(
        conn.execute(
            """
            SELECT source,
                   SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN status='sent' THEN 1 ELSE 0 END) AS sent,
                   SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN status='skipped' THEN 1 ELSE 0 END) AS skipped,
                   COUNT(*) AS total
            FROM email_queue
            GROUP BY source
            ORDER BY source
            """
        )
    )
    pending_total = pending_count(conn)
    sent_today = sent_count(conn, cycle_date=today.isoformat())
    sent_total = sent_count(conn)
    html_files = conn.execute(
        "SELECT COUNT(*) AS c FROM processed_html_files"
    ).fetchone()["c"]
    scrape_days = conn.execute(
        "SELECT COUNT(*) AS c FROM linkedin_scrape_days"
    ).fetchone()["c"]
    search_runs_n = conn.execute("SELECT COUNT(*) AS c FROM search_runs").fetchone()["c"]

    # --- Window coverage table ---
    covered_set = {d.isoformat() for d in covered}
    window_rows = []
    for d in window:
        iso = d.isoformat()
        if iso in covered_set:
            meta = conn.execute(
                "SELECT covered_at, run_id FROM covered_search_dates WHERE search_date = ?",
                (iso,),
            ).fetchone()
            window_rows.append(
                [
                    esc(d.strftime("%d %b %Y")),
                    '<span class="badge badge-sent">covered</span>',
                    esc(meta["covered_at"] if meta else ""),
                    esc(meta["run_id"] if meta else ""),
                ]
            )
        else:
            window_rows.append(
                [
                    esc(d.strftime("%d %b %Y")),
                    '<span class="badge badge-pending">uncovered</span>',
                    "",
                    "",
                ]
            )

    # --- Search runs ---
    run_rows = []
    for r in conn.execute(
        "SELECT run_id, created_at, after_date, before_date, dates_json FROM search_runs ORDER BY created_at DESC LIMIT 20"
    ):
        run_rows.append(
            [
                esc(r["created_at"]),
                esc(r["run_id"]),
                esc(r["after_date"]),
                esc(r["before_date"]),
                esc(trunc(r["dates_json"], 100)),
            ]
        )

    # --- Email by source ---
    source_rows = []
    for r in email_by_source:
        source_rows.append(
            [
                esc(r["source"]),
                esc(r["pending"]),
                esc(r["sent"]),
                esc(r["failed"]),
                esc(r["skipped"]),
                esc(r["total"]),
            ]
        )

    # --- Email queue detail ---
    email_rows = []
    for r in conn.execute(
        """
        SELECT id, status, source, email, title, source_file, post_url,
               cycle_date, created_at, sent_at, error
        FROM email_queue
        ORDER BY
          CASE status
            WHEN 'pending' THEN 0
            WHEN 'failed' THEN 1
            WHEN 'skipped' THEN 2
            ELSE 3
          END,
          id DESC
        LIMIT 200
        """
    ):
        title = esc(trunc(r["title"], 60))
        link = ""
        if r["post_url"]:
            link = f'<a href="{esc(r["post_url"])}" target="_blank" rel="noopener">post</a>'
        email_rows.append(
            [
                esc(r["id"]),
                status_badge(r["status"]),
                esc(r["source"]),
                esc(r["email"]),
                title,
                esc(trunc(r["source_file"], 40)),
                link,
                esc(r["cycle_date"]),
                esc(r["created_at"]),
                esc(r["sent_at"] or ""),
                esc(trunc(r["error"], 60)),
            ]
        )

    # --- Processed HTML ---
    html_rows = []
    for r in conn.execute(
        """
        SELECT filename, processed_at, posts_found, emails_found, no_email_found
        FROM processed_html_files
        ORDER BY processed_at DESC
        """
    ):
        html_rows.append(
            [
                esc(trunc(r["filename"], 70)),
                esc(r["processed_at"]),
                esc(r["posts_found"]),
                esc(r["emails_found"]),
                esc(r["no_email_found"]),
            ]
        )

    # --- Scrape days ---
    scrape_rows = []
    for r in conn.execute(
        """
        SELECT scrape_date, completed_at, posts_opened, output_file
        FROM linkedin_scrape_days
        ORDER BY scrape_date DESC
        """
    ):
        scrape_rows.append(
            [
                esc(r["scrape_date"]),
                esc(r["completed_at"]),
                esc(r["posts_opened"]),
                esc(trunc(r["output_file"], 80)),
            ]
        )

    pending_html = email_by_status.get("pending", 0)
    sent_html = email_by_status.get("sent", 0)
    failed_html = email_by_status.get("failed", 0)
    skipped_html = email_by_status.get("skipped", 0)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LinkedIn Recruitment Status Report — {esc(today.isoformat())}</title>
<style>
:root {{
  --ink:#152033; --muted:#667085; --line:#e5e7eb; --bg:#f4f6fa; --card:#fff;
  --blue:#2563eb; --green:#15803d; --amber:#b45309; --red:#b91c1c;
}}
* {{ box-sizing:border-box; }}
body {{
  margin:0; padding:28px 16px 48px;
  background:var(--bg); color:var(--ink);
  font:15px/1.45 "Segoe UI", Arial, sans-serif;
}}
main {{ max-width:1100px; margin:0 auto; }}
h1 {{ margin:0 0 6px; font-size:26px; }}
h2 {{ margin:28px 0 10px; font-size:18px; }}
.sub {{ color:var(--muted); margin:0 0 18px; }}
.cards {{
  display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr));
  gap:10px; margin:16px 0 8px;
}}
.card {{
  background:var(--card); border:1px solid var(--line); border-radius:10px;
  padding:14px 12px;
}}
.card .n {{ font-size:24px; font-weight:700; }}
.card .l {{ color:var(--muted); font-size:12px; margin-top:4px; }}
.table-wrap {{ overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:10px; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; }}
th, td {{ padding:8px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
th {{ background:#eef2f7; font-weight:600; white-space:nowrap; }}
tr:last-child td {{ border-bottom:none; }}
.badge {{
  display:inline-block; padding:2px 8px; border-radius:999px;
  font-size:12px; font-weight:600;
}}
.badge-pending {{ background:#fff7ed; color:var(--amber); }}
.badge-sent {{ background:#ecfdf3; color:var(--green); }}
.badge-failed {{ background:#fef2f2; color:var(--red); }}
.badge-skipped {{ background:#eef2ff; color:#3730a3; }}
.badge-covered {{ background:#ecfdf3; color:var(--green); }}
.badge-uncovered {{ background:#fff7ed; color:var(--amber); }}
.empty {{ color:var(--muted); font-style:italic; }}
footer {{ margin-top:28px; color:var(--muted); font-size:12px; }}
a {{ color:var(--blue); }}
code {{ background:#eef0f4; padding:1px 5px; border-radius:4px; font-size:12px; }}
</style>
</head>
<body>
<main>
<header>
  <h1>LinkedIn Recruitment Status Report</h1>
  <p class="sub">Generated {esc(generated)} &middot; Today {esc(today.strftime("%d %b %Y"))}</p>
</header>

<section class="cards">
  <div class="card"><div class="n">{esc(pending_total)}</div><div class="l">Pending emails</div></div>
  <div class="card"><div class="n">{esc(sent_today)}</div><div class="l">Sent today</div></div>
  <div class="card"><div class="n">{esc(sent_total)}</div><div class="l">Sent total</div></div>
  <div class="card"><div class="n">{esc(failed_html)}</div><div class="l">Failed</div></div>
  <div class="card"><div class="n">{esc(skipped_html)}</div><div class="l">Skipped (non-IT)</div></div>
  <div class="card"><div class="n">{esc(len(covered))}/{esc(len(window))}</div><div class="l">Dates covered (window)</div></div>
  <div class="card"><div class="n">{esc(html_files)}</div><div class="l">HTML files processed</div></div>
  <div class="card"><div class="n">{esc(scrape_days)}</div><div class="l">Scrape days</div></div>
  <div class="card"><div class="n">{esc(search_runs_n)}</div><div class="l">Search runs</div></div>
</section>

<h2>1. Current 5-day search window</h2>
<p class="sub">Exclusive of today. Uncovered days will be picked up by Script 1.</p>
{rows_to_table(["Date", "Status", "Covered at", "Run ID"], window_rows)}

<h2>2. Email queue by source</h2>
{rows_to_table(["Source", "Pending", "Sent", "Failed", "Skipped", "Total"], source_rows, "No emails in queue yet.")}
<p class="sub">Status totals — pending: {esc(pending_html)}, sent: {esc(sent_html)}, failed: {esc(failed_html)}, skipped: {esc(skipped_html)}</p>

<h2>3. Email queue detail</h2>
<p class="sub">Up to 200 rows; pending and failed listed first.</p>
{rows_to_table(
    ["ID", "Status", "Source", "Email", "Title", "Source file", "Link", "Cycle date", "Created", "Sent", "Error"],
    email_rows,
    "No email queue rows.",
)}

<h2>4. Processed LinkedIn-Post HTML files</h2>
{rows_to_table(
    ["Filename", "Processed at", "Posts", "Emails in snippets", "No-email posts"],
    html_rows,
    "No HTML files processed yet.",
)}

<h2>5. LinkedIn scrape days (Script 3)</h2>
{rows_to_table(
    ["Scrape date", "Completed at", "Posts opened", "Output file"],
    scrape_rows,
    "No scrape days recorded yet.",
)}

<h2>6. Recent Script 1 search runs</h2>
{rows_to_table(
    ["Created", "Run ID", "After", "Before", "Dates JSON"],
    run_rows,
    "No search runs yet.",
)}

<footer>
  Database: <code>data/linkedin_recruitment.db</code> &middot;
  Report folder: <code>data/reports/</code>
</footer>
</main>
</body>
</html>
"""


def open_in_edge(path: Path) -> None:
    edge = find_edge_path()
    subprocess.Popen([str(edge), str(path)], close_fds=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate an HTML status report from the recruitment database."
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Write the report without opening Edge.",
    )
    parser.add_argument(
        "--out",
        type=str,
        default="",
        help="Optional output path (default: data/reports/status_report_TIMESTAMP.html).",
    )
    args = parser.parse_args()

    conn = connect_db()
    report_html = build_report(conn)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / out_path
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        out_path = REPORTS_DIR / f"status_report_{stamp}.html"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report_html, encoding="utf-8")
    # Also write a stable "latest" copy for easy bookmarking
    latest = REPORTS_DIR / "status_report_latest.html"
    latest.write_text(report_html, encoding="utf-8")

    print(f"Report written: {out_path}")
    print(f"Latest copy:    {latest}")

    if not args.no_open:
        print("Opening in Microsoft Edge...")
        open_in_edge(out_path)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
