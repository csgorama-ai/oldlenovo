"""
Script 4 — Generate an HTML status report from the recruitment SQLite database.

Focused on today's activity and still-open work (pending emails, current search
window). Historical cumulative queues are left in older report files / the DB.
Opens the report in Microsoft Edge by default.
"""

from __future__ import annotations

import argparse
import html
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta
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
    uncovered_dates,
    window_dates,
)

REPORTS_DIR = DATA_DIR / "reports"
SCRIPT10_LOGS = ROOT / "10_Split_Title_Hiring_Batched_Launcher" / "logs"
SEQUENCE_LOGS = ROOT / "11_Overnight_Sequence" / "logs"
QUERY_LINE = re.compile(r"^\d{2}:\d{2}:\d{2}\s+\[\d+, \d+ left\]\s+(.+?)(?: - page (\d+)| page (\d+):)")
BLOCK_LINE = re.compile(r"Google block \(([^)]+)\)")
LOG_STAMP = re.compile(r"^(\d{2}):(\d{2}):(\d{2})\b")
LOG_DAY = re.compile(r"run_(\d{4}-\d{2}-\d{2})\.log$")
RESUME_LINE = re.compile(r"(\d+) already done or dropped in an earlier session")
TIME_PARTS = (
    ("search", "Searching and saving"),
    ("query_pause", "Pauses between queries"),
    ("soft_pause", "Cooldowns after a soft block"),
    ("batch_rest", "Rests between batches"),
    ("long_break", "Breaks after every 8 batches"),
    ("empty_rest", "Rests after empty first pages"),
    ("captcha", "CAPTCHA waits"),
    ("block_rest", "Rests after a Google block"),
    ("internet", "Internet down or too slow"),
    ("other_wait", "Other waits"),
)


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


def _count_sent_today(conn, today_iso: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS c FROM email_queue
        WHERE status = 'sent' AND substr(COALESCE(sent_at, ''), 1, 10) = ?
        """,
        (today_iso,),
    ).fetchone()
    return int(row["c"])


def _count_status_today(conn, status: str, today_iso: str) -> int:
    """Count skipped/failed whose cycle or last update falls on today."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS c FROM email_queue
        WHERE status = ?
          AND (
            cycle_date = ?
            OR substr(COALESCE(sent_at, created_at), 1, 10) = ?
          )
        """,
        (status, today_iso, today_iso),
    ).fetchone()
    return int(row["c"])


def _email_detail_rows(conn, where_sql: str, params: tuple) -> list[list]:
    rows: list[list] = []
    for r in conn.execute(
        f"""
        SELECT id, status, source, email, title, post_url,
               sent_at, error
        FROM email_queue
        WHERE {where_sql}
        ORDER BY
          CASE status
            WHEN 'pending' THEN 0
            WHEN 'failed' THEN 1
            WHEN 'skipped' THEN 2
            ELSE 3
          END,
          id DESC
        LIMIT 100
        """,
        params,
    ):
        link = ""
        if r["post_url"]:
            link = (
                f'<a href="{esc(r["post_url"])}" target="_blank" rel="noopener">post</a>'
            )
        rows.append(
            [
                esc(r["id"]),
                status_badge(r["status"]),
                esc(r["source"]),
                esc(r["email"]),
                esc(trunc(r["title"], 60)),
                link,
                esc(r["sent_at"] or ""),
                esc(trunc(r["error"], 60)),
            ]
        )
    return rows


def latest_script10_log() -> Path | None:
    if not SCRIPT10_LOGS.is_dir():
        return None
    logs = [p for p in SCRIPT10_LOGS.glob("run_*.log") if p.is_file()]
    if not logs:
        return None
    return max(logs, key=lambda p: p.stat().st_mtime)


def current_cycle_lines(lines: list[str]) -> tuple[list[str], str]:
    """Keep the latest Script 10 cycle.

    A Google-block restart, or a watchdog restart that resumes saved pages, reprints
    Days to search and is not a new cycle.
    """
    start = 0
    started = ""
    for i, line in enumerate(lines):
        if "Days to search:" not in line:
            continue
        nearby = lines[i:i + 15]
        if any("New session after a Google block" in item for item in nearby):
            continue
        resumed = False
        for item in nearby:
            match = RESUME_LINE.search(item)
            if match and int(match.group(1)) > 0:
                resumed = True
                break
        if resumed:
            continue
        start = i
        started = line.split("Days to search:", 1)[-1].strip()
    return lines[start:], started


def script10_block_failures() -> tuple[Path | None, list[list[str]], dict[str, int], str]:
    """Queries in the current Script 10 cycle that failed on a CAPTCHA, hard block, or soft block."""
    counts = {"captcha": 0, "hard": 0, "soft": 0, "dropped": 0}
    rows: list[list[str]] = []
    log_path = latest_script10_log()
    if log_path is None:
        return None, rows, counts, ""
    current = ""
    cycle = ""
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return log_path, rows, counts, ""
    lines, cycle = current_cycle_lines(lines)
    for line in lines:
        query = QUERY_LINE.match(line)
        if query:
            page = query.group(2) or query.group(3) or ""
            current = query.group(1).strip()
            if page:
                current = f"{current} (page {page})"
            if "dropped (page" in line:
                counts["dropped"] += 1
                rows.append([esc(current), "Dropped after an earlier block", esc(line[:8])])
            continue
        block = BLOCK_LINE.search(line)
        if block and "this query is dropped" in line:
            kind = block.group(1)
            if kind == "captcha":
                label = "CAPTCHA"
                counts["captcha"] += 1
            elif kind == "soft_block":
                label = "Hard block"
                counts["hard"] += 1
            else:
                label = "Hard block"
                counts["hard"] += 1
            rows.append([esc(current or "unknown query"), esc(label), esc(line[:8])])
            continue
        if "soft block on this query" in line:
            counts["soft"] += 1
            rows.append([esc(current or "unknown query"), "Soft block", esc(line[:8])])
    return log_path, rows, counts, cycle


def fmt_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} h {minutes} min"
    if minutes:
        return f"{minutes} min"
    return f"{secs} s"


def _log_day(log_path: Path) -> date:
    match = LOG_DAY.search(log_path.name)
    if match:
        return date.fromisoformat(match.group(1))
    return date.today()


def _line_time(line: str, day: date, previous: datetime | None) -> datetime | None:
    match = LOG_STAMP.match(line)
    if not match:
        return None
    stamp = datetime.combine(
        day,
        time(int(match.group(1)), int(match.group(2)), int(match.group(3))),
    )
    if previous and stamp + timedelta(hours=12) < previous:
        stamp += timedelta(days=1)
    return stamp


def _time_kind(line: str) -> str | None:
    """Category that starts at this log line. None keeps the previous category.

    Saves and 'min left' lines happen during a pause or rest, so they do not end it.
    """
    if " min left" in line or "saved ->" in line or "still waiting for:" in line or ">>> PROGRESS " in line:
        return None
    if "rest cut short" in line or "internet is usable again" in line:
        return "search"
    if "resting " in line:
        if "longer break" in line:
            return "long_break"
        if "several first pages" in line:
            return "empty_rest"
        if "after a CAPTCHA" in line:
            return "captcha"
        if "blocks in a row" in line or "before starting again" in line:
            return "block_rest"
        if "before the next batch" in line:
            return "batch_rest"
        return "other_wait"
    if "pause " in line and "cooldown after soft block" in line:
        return "soft_pause"
    if re.search(r"\bpause \d+s", line):
        return "query_pause"
    if "waiting (captcha)" in line or "Google CAPTCHA" in line or "CAPTCHA not ticked" in line:
        return "captcha"
    if (
        "internet is down" in line
        or "internet is too slow" in line
        or "waiting for the internet" in line
        or "still waiting for the internet" in line
    ):
        return "internet"
    if "waiting (" in line:
        return "other_wait"
    if QUERY_LINE.match(line) or "results page ready" in line or "=== Batch " in line:
        return "search"
    if "Finished:" in line or "Days to search:" in line:
        return "search"
    return None


def script10_time_breakup() -> dict:
    """Wall-clock time of the current Script 10 cycle, split by what the log was doing."""
    empty = {
        "log": None,
        "cycle": "",
        "started": "",
        "ended": "",
        "running": False,
        "total": 0.0,
        "parts": [],
    }
    log_path = latest_script10_log()
    if log_path is None:
        return empty
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return empty
    lines, cycle = current_cycle_lines(lines)
    day = _log_day(log_path)
    stamped: list[tuple[datetime, str]] = []
    previous = None
    finished = False
    for line in lines:
        stamp = _line_time(line, day, previous)
        if stamp is None:
            continue
        previous = stamp
        stamped.append((stamp, line))
        if "Finished:" in line:
            finished = True
    if not stamped:
        empty["log"] = log_path
        empty["cycle"] = cycle
        return empty

    start = stamped[0][0]
    last = stamped[-1][0]
    running = (not finished) and (datetime.now() - last).total_seconds() <= 180
    end = datetime.now() if running else last
    if end < last:
        end = last

    totals = {key: 0.0 for key, _label in TIME_PARTS}
    current = "search"
    previous_stamp = start
    for stamp, line in stamped:
        totals[current] += max(0.0, (stamp - previous_stamp).total_seconds())
        kind = _time_kind(line)
        if kind is not None:
            current = kind
        previous_stamp = stamp
    totals[current] += max(0.0, (end - previous_stamp).total_seconds())
    total = max(0.0, (end - start).total_seconds())
    parts = [(label, totals[key]) for key, label in TIME_PARTS if totals[key] >= 1]
    return {
        "log": log_path,
        "cycle": cycle,
        "started": start.strftime("%H:%M"),
        "ended": end.strftime("%H:%M"),
        "running": running,
        "total": total,
        "parts": parts,
    }


def overnight_time_rows() -> list[list[str]]:
    """Script 11 step times from today's sequence log, when that launcher was used."""
    if not SEQUENCE_LOGS.is_dir():
        return []
    logs = [p for p in SEQUENCE_LOGS.glob("sequence_*.log") if p.is_file()]
    if not logs:
        return []
    log_path = max(logs, key=lambda p: p.stat().st_mtime)
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    start_at = 0
    for i, line in enumerate(lines):
        if "Overnight sequence:" in line:
            start_at = i
    rows: list[list[str]] = []
    step_name = ""
    step_started = ""
    for line in lines[start_at:]:
        stamp = line[:8] if LOG_STAMP.match(line) else ""
        if "=== step " in line and ":" in line:
            found = re.search(r"=== step \d+ of \d+:\s*(.+?)\s*===", line)
            step_name = found.group(1).strip() if found else line.strip()
            step_started = stamp
            rows.append([esc(step_name), esc(step_started), "", "Running"])
        elif "finished with exit code" in line and rows:
            mins = ""
            found = re.search(r"after (\d+) min", line)
            if found:
                mins = f"{found.group(1)} min"
            status = "Finished" if "exit code 0" in line else "Ended"
            rows[-1] = [esc(step_name or rows[-1][0]), esc(step_started), esc(mins), esc(status)]
        elif "stopped by you" in line and rows and rows[-1][3] == "Running":
            rows[-1][3] = "Stopped"
    return rows


def build_report(conn) -> str:
    today = date.today()
    today_iso = today.isoformat()
    generated = now_iso()
    window = window_dates(today)
    uncovered = uncovered_dates(conn, today)
    covered = [d for d in window if d not in uncovered]

    pending_total = pending_count(conn)
    sent_today = _count_sent_today(conn, today_iso)
    skipped_today = _count_status_today(conn, "skipped", today_iso)
    failed_today = _count_status_today(conn, "failed", today_iso)
    block_log, block_rows, block_counts, block_cycle = script10_block_failures()
    block_total = block_counts["captcha"] + block_counts["hard"] + block_counts["soft"]
    timing = script10_time_breakup()
    sequence_rows = overnight_time_rows()
    time_rows = [
        [esc(label), esc(fmt_duration(seconds)), esc(f"{(seconds / timing['total'] * 100):.0f}%" if timing["total"] else "")]
        for label, seconds in timing["parts"]
    ]
    if timing["parts"]:
        time_rows.append(["<strong>Total</strong>", f"<strong>{esc(fmt_duration(timing['total']))}</strong>", "100%"])
    time_state = "still running" if timing["running"] else "finished or stopped"
    time_span = ""
    if timing["started"]:
        time_span = f" From {timing['started']} to {timing['ended']} ({time_state})."

    # Today's activity by source (not lifetime totals)
    today_by_source = list(
        conn.execute(
            """
            SELECT source,
                   SUM(CASE WHEN status='pending'
                            AND cycle_date = ? THEN 1 ELSE 0 END) AS pending_today,
                   SUM(CASE WHEN status='sent'
                            AND substr(COALESCE(sent_at, ''), 1, 10) = ?
                            THEN 1 ELSE 0 END) AS sent_today,
                   SUM(CASE WHEN status='failed'
                            AND (cycle_date = ?
                                 OR substr(COALESCE(sent_at, created_at), 1, 10) = ?)
                            THEN 1 ELSE 0 END) AS failed_today,
                   SUM(CASE WHEN status='skipped'
                            AND (cycle_date = ?
                                 OR substr(COALESCE(sent_at, created_at), 1, 10) = ?)
                            THEN 1 ELSE 0 END) AS skipped_today
            FROM email_queue
            GROUP BY source
            HAVING pending_today + sent_today + failed_today + skipped_today > 0
            ORDER BY source
            """,
            (today_iso, today_iso, today_iso, today_iso, today_iso, today_iso),
        )
    )
    source_rows = [
        [
            esc(r["source"]),
            esc(r["pending_today"]),
            esc(r["sent_today"]),
            esc(r["failed_today"]),
            esc(r["skipped_today"]),
        ]
        for r in today_by_source
    ]

    # Today's still-open pending only (older pending stay in prior reports / DB)
    older_pending = int(
        conn.execute(
            """
            SELECT COUNT(*) AS c FROM email_queue
            WHERE status = 'pending' AND cycle_date != ?
            """,
            (today_iso,),
        ).fetchone()["c"]
    )
    pending_rows = _email_detail_rows(
        conn,
        "status = 'pending' AND cycle_date = ?",
        (today_iso,),
    )

    # Today's non-pending transactions only (by send/update day)
    today_tx_rows = _email_detail_rows(
        conn,
        """
        status != 'pending'
        AND (
          (status = 'sent' AND substr(COALESCE(sent_at, ''), 1, 10) = ?)
          OR (status IN ('failed', 'skipped')
              AND (cycle_date = ?
                   OR substr(COALESCE(sent_at, created_at), 1, 10) = ?))
        )
        """,
        (today_iso, today_iso, today_iso),
    )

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

    # Today's scrape only
    scrape_rows = []
    for r in conn.execute(
        """
        SELECT scrape_date, completed_at, posts_opened, output_file
        FROM linkedin_scrape_days
        WHERE scrape_date = ?
        """,
        (today_iso,),
    ):
        scrape_rows.append(
            [
                esc(r["scrape_date"]),
                esc(r["completed_at"]),
                esc(r["posts_opened"]),
                esc(trunc(r["output_file"], 80)),
            ]
        )

    # Latest Script 1 run only
    run_rows = []
    for r in conn.execute(
        """
        SELECT run_id, created_at, after_date, before_date, dates_json
        FROM search_runs
        ORDER BY created_at DESC
        LIMIT 1
        """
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

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LinkedIn Recruitment Status Report — {esc(today_iso)}</title>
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
  <p class="sub">Generated {esc(generated)} &middot; Today {esc(today.strftime("%d %b %Y"))} &middot; Today-focused (older reports keep history)</p>
</header>

<section class="cards">
  <div class="card"><div class="n">{esc(pending_total)}</div><div class="l">Pending (open)</div></div>
  <div class="card"><div class="n">{esc(sent_today)}</div><div class="l">Sent today</div></div>
  <div class="card"><div class="n">{esc(skipped_today)}</div><div class="l">Skipped today</div></div>
  <div class="card"><div class="n">{esc(failed_today)}</div><div class="l">Failed today</div></div>
  <div class="card"><div class="n">{esc(len(covered))}/{esc(len(window))}</div><div class="l">Dates covered (window)</div></div>
  <div class="card"><div class="n">{esc(block_counts["captcha"])}</div><div class="l">CAPTCHA failures</div></div>
  <div class="card"><div class="n">{esc(block_counts["hard"])}</div><div class="l">Hard-block failures</div></div>
  <div class="card"><div class="n">{esc(block_counts["soft"])}</div><div class="l">Soft-block failures</div></div>
  <div class="card"><div class="n">{esc(block_counts["captcha"] + block_counts["hard"])}</div><div class="l">Hard blocks this cycle</div></div>
  <div class="card"><div class="n">{esc(fmt_duration(timing["total"]) if timing["total"] else "—")}</div><div class="l">Script 10 time this cycle</div></div>
</section>

<h2>1. Current 5-day search window</h2>
<p class="sub">Exclusive of today. Uncovered days will be picked up by Script 1.</p>
{rows_to_table(["Date", "Status", "Covered at", "Run ID"], window_rows)}

<h2>2. Today's email activity by source</h2>
<p class="sub">Counts for {esc(today_iso)} only — not lifetime totals.</p>
{rows_to_table(
    ["Source", "Pending today", "Sent today", "Failed today", "Skipped today"],
    source_rows,
    "No email activity for today yet.",
)}

<h2>3. Today's pending emails</h2>
<p class="sub">Cycle date {esc(today_iso)} — queued and still pending. Cap 100.
{" Older pending still open: " + esc(older_pending) + " (see earlier reports)." if older_pending else ""}</p>
{rows_to_table(
    ["ID", "Status", "Source", "Email", "Title", "Link", "Sent", "Error"],
    pending_rows,
    "No pending emails for today.",
)}

<h2>4. Today's email transactions</h2>
<p class="sub">Cycle date {esc(today_iso)} — sent, failed, or skipped. Cap 100. Open older reports for prior days.</p>
{rows_to_table(
    ["ID", "Status", "Source", "Email", "Title", "Link", "Sent", "Error"],
    today_tx_rows,
    "No sent/failed/skipped transactions for today yet.",
)}

<h2>5. Today's LinkedIn scrape (Script 3)</h2>
{rows_to_table(
    ["Scrape date", "Completed at", "Posts opened", "Output file"],
    scrape_rows,
    "No scrape recorded for today.",
)}

<h2>6. Time taken in this Script 10 cycle</h2>
<p class="sub">Current cycle{(" — " + esc(timing["cycle"])) if timing["cycle"] else ""}{(" (" + esc(timing["log"].name) + ")") if timing["log"] else ""}.{esc(time_span)}
The breakup follows the Script 10 log: searching and saving, the pauses and rests, CAPTCHA waits, Google-block rests, and time spent waiting for the internet.</p>
{rows_to_table(
    ["Part", "Time", "Share"],
    time_rows,
    "No Script 10 log for this cycle yet.",
)}
{("<h3>Overnight sequence</h3>" + rows_to_table(["Step", "Started", "Time", "Status"], sequence_rows)) if sequence_rows else ""}

<h2>7. Google blocks in this Script 10 cycle</h2>
<p class="sub">Current cycle{(" — " + esc(block_cycle)) if block_cycle else ""}{(" (" + esc(block_log.name) + ")") if block_log else ""}.
Soft blocks: {esc(block_counts["soft"])}. Hard blocks: {esc(block_counts["captcha"] + block_counts["hard"])} ({esc(block_counts["captcha"])} CAPTCHA, {esc(block_counts["hard"])} other hard block).
CAPTCHA is Google's "I'm not a robot" page. A hard block is a Google block where the control search was blocked too, or the page never loaded.
A soft block is a query that came back with no results while the control search still worked.
{esc(block_total)} quer{"y" if block_total == 1 else "ies"} failed.
{(" " + esc(block_counts["dropped"]) + " later page(s) were dropped because an earlier page was blocked.") if block_counts["dropped"] else ""}</p>
{rows_to_table(
    ["Query", "Failure", "Time"],
    block_rows,
    "No CAPTCHA, hard-block, or soft-block failures in the latest Script 10 log.",
)}

<h2>8. Latest Script 1 search run</h2>
{rows_to_table(
    ["Created", "Run ID", "After", "Before", "Dates JSON"],
    run_rows,
    "No search runs yet.",
)}

<footer>
  Database: <code>data/linkedin_recruitment.db</code> &middot;
  Report folder: <code>data/reports/</code> (timestamped files keep older snapshots)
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
