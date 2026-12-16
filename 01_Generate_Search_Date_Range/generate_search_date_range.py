"""
Script 1 — Generate Open-LinkedIn-Recruitment-Search.ps1 / .bat for uncovered dates.

Looks at the last 5 calendar days excluding today. Dates already stored in the DB
are skipped for *new* coverage so successive runs do not overlap.

Every run overwrites:
  - linkedin_recruitment_searches.html  (built in Python — avoids PS CSS/-- parsing bugs)
  - Open-LinkedIn-Recruitment-Search.ps1  (thin Edge launcher)
  - Open-LinkedIn-Recruitment-Search.bat

Outputs are written into this folder and mirrored to the project root.
If the whole window is already covered, files are still rewritten from the last run.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(ROOT))

from shared.common import (  # noqa: E402
    connect_db,
    find_edge_path,
    mark_dates_covered,
    new_run_id,
    now_iso,
    uncovered_dates,
    window_dates,
)

OUT_PS1 = "Open-LinkedIn-Recruitment-Search.ps1"
OUT_BAT = "Open-LinkedIn-Recruitment-Search.bat"
OUT_HTML = "linkedin_recruitment_searches.html"

# Shared hiring + CV/contact clauses (kept short — long OR lists make Google soft-block more often)
_HIRING = (
    '(hiring OR "looking for" OR recruitment OR recruiting OR '
    "vacancy OR vacancies OR opening OR openings)"
)
_CV = (
    '("send CV" OR "send your CV" OR "send resume" OR "send your resume" OR '
    '"share your CV" OR "email your CV" OR "DM me" OR "apply here")'
)

ROLES = [
    ("Program Director / Program Manager", "Program leadership hiring posts asking for CV/resume or apply."),
    ("Project Director / Project Manager", "Project leadership hiring posts requesting CVs or resumes."),
    ("Delivery Director / Delivery Manager", "Delivery leadership hiring posts requesting CVs or resumes."),
    ("CTO / Technology Director", "CTO, CIO and technology director hiring posts."),
    ("Engineering Director / VP Engineering", "Engineering leadership hiring posts requesting applications."),
    ("Product Director / Product Management", "Product leadership and senior PM hiring posts."),
    ("Digital Transformation Director", "Digital / IT transformation leadership hiring posts."),
    ("COO / Business Operations Director", "COO and operations director hiring posts."),
    ("PMO Director / Portfolio Management", "PMO and portfolio leadership hiring posts."),
    ("SaaS Director / SaaS Operations", "SaaS director and operations hiring posts."),
    ("Strategy & Transformation Director", "Strategy and transformation leadership hiring posts."),
    ("GCC / India Leadership", "GCC head and India leadership hiring posts."),
    ("AI / GenAI Program Leadership", "AI program, AI transformation and GenAI leadership hiring posts."),
    ("Telecom OSS/BSS & Billing", "Telecom OSS/BSS, billing and revenue platform delivery hiring posts."),
]
# The TPO / campus placement search moved to 06_TPO_Campus_Contacts (RUN_06A opens it).

# Cards with their own full query (no role-title / hiring / CV clauses). Dates are added as usual.
# Hashtags: Google matches the word without '#', so both "#campushiring" and "campus hiring" are listed.
CUSTOM_QUERY_BODIES: dict[str, str] = {}

# Profile cards search by the poster's NAME (searching by URL handle, e.g. site:linkedin.com/posts/taomar_,
# returned only one result). Google's after:/before: returned zero results for a name search, so these
# cards use Google's own "Past week" time filter instead of the dashboard date range.
# The list lives in profile_cards.csv beside this script: one card per row with Active = yes.
# "Name" must be the name as it appears in the post title ("<Name>'s Post").
PROFILE_CSV = SCRIPT_DIR / "profile_cards.csv"
PROFILE_PERIOD = "w"          # Google time filter: "d" day, "w" week, "m" month
_PROFILE_HIRING = '(hiring OR "looking for" OR position OR opening OR openings)'


def load_profile_cards(path: Path = PROFILE_CSV) -> dict[str, str]:
    """Card name -> person name, from the CSV. Missing file = no profile cards."""
    import csv

    cards: dict[str, str] = {}
    if not path.exists():
        print(f"(No {path.name} found - no profile cards.)")
        return cards
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("Name") or "").strip()
            active = (row.get("Active") or "yes").strip().lower()
            if name and active not in ("no", "n", "false", "0"):
                cards[f"Profile: {name}"] = name
    return cards


PROFILE_CARDS = load_profile_cards()
ROLES.extend((card, "Profile search by name") for card in PROFILE_CARDS)

# Role-specific title groups + shared hiring/CV clauses (dates appended by build_search_url).
# No @ filter — Google handles punctuation inconsistently and can hide relevant posts.
_TITLE_GROUPS = {
    "Program Director / Program Manager": (
        '("Program Manager" OR "Senior Program Manager" OR "Program Director" OR '
        '"IT Program Manager" OR "Technical Program Manager" OR '
        '"Software Program Manager" OR "Technology Program Manager" OR '
        '"Program Management Director")'
    ),
    "Project Director / Project Manager": (
        '("Project Manager" OR "Senior Project Manager" OR "Project Director" OR '
        '"IT Project Manager" OR "Technical Project Manager" OR '
        '"Software Project Manager" OR "Technology Project Manager" OR '
        '"Project Management Director")'
    ),
    "Delivery Director / Delivery Manager": (
        '("Delivery Manager" OR "Senior Delivery Manager" OR "Delivery Director" OR '
        '"Head of Delivery" OR "IT Delivery Manager" OR "Technology Delivery Manager" OR '
        '"Software Delivery Manager" OR "Service Delivery Manager" OR '
        '"Client Delivery Manager")'
    ),
    "CTO / Technology Director": (
        '("Chief Technology Officer" OR CTO OR "Technology Director" OR '
        '"Director of Technology" OR "VP Technology" OR "Vice President Technology" OR '
        '"IT Director" OR "Director of IT" OR "Head of Technology" OR "Head of IT" OR '
        '"Technology Head" OR "Chief Information Officer" OR CIO)'
    ),
    "Engineering Director / VP Engineering": (
        '("Engineering Director" OR "Director of Engineering" OR "VP Engineering" OR '
        '"Vice President Engineering" OR "Head of Engineering" OR '
        '"Software Engineering Director" OR "Director Software Development" OR '
        '"Head of Software Development" OR "Application Development Director" OR '
        '"Development Manager")'
    ),
    "Product Director / Product Management": (
        '("Product Director" OR "Director of Product" OR "VP Product" OR '
        '"Vice President Product" OR "Chief Product Officer" OR CPO OR '
        '"Head of Product" OR "Senior Product Manager" OR '
        '"Product Management Director" OR "Technical Product Manager" OR '
        '"SaaS Product Manager")'
    ),
    "Digital Transformation Director": (
        '("Digital Transformation Director" OR "Director Digital Transformation" OR '
        '"Head of Digital Transformation" OR "IT Transformation Director" OR '
        '"Business Transformation Director" OR "Digital Strategy Director" OR '
        '"Technology Transformation Manager" OR "Transformation Program Director")'
    ),
    "COO / Business Operations Director": (
        '("Chief Operating Officer" OR COO OR "Operations Director" OR '
        '"Director of Operations" OR "Business Operations Director" OR '
        '"Head of Operations" OR "Technology Operations Director" OR '
        '"VP Operations" OR "Vice President Operations")'
    ),
    "PMO Director / Portfolio Management": (
        '("PMO Director" OR "Director of PMO" OR "Head of PMO" OR "PMO Manager" OR '
        '"Portfolio Director" OR "Director of Portfolio Management" OR '
        '"Program Portfolio Manager" OR "Portfolio Management")'
    ),
    "SaaS Director / SaaS Operations": (
        '("SaaS Director" OR "Director of SaaS" OR "Head of SaaS" OR '
        '"SaaS Operations Director" OR "SaaS Operations Manager" OR '
        '"Software as a Service" OR "SaaS Business Head" OR "SaaS Product Director")'
    ),
    "Strategy & Transformation Director": (
        '("Strategy Director" OR "Director of Strategy" OR '
        '"Business Transformation Director" OR "Strategic Transformation Director" OR '
        '"Head of Business Transformation" OR "Technology Strategy Director" OR '
        '"Strategy and Transformation" OR "Transformation Director")'
    ),
    "GCC / India Leadership": (
        '("GCC Head" OR "Head of GCC" OR "GCC Leader" OR "GCC Director" OR '
        '"Global Capability Center" OR "Global Capability Centre" OR "India Head" OR '
        '"Head of India" OR "Country Head India" OR "India Country Manager" OR '
        '"India Managing Director" OR "Head of India Operations")'
    ),
    "AI / GenAI Program Leadership": (
        '("AI Program Manager" OR "AI Program Director" OR "AI Transformation" OR '
        '"Head of AI" OR "Director of AI" OR "AI Director" OR "GenAI Lead" OR '
        '"GenAI Program Manager" OR "Generative AI Program" OR "AI Delivery Manager" OR '
        '"AI Product Manager" OR "AI Strategy Director" OR "AI Practice Head")'
    ),
    "Telecom OSS/BSS & Billing": (
        '("OSS/BSS" OR "BSS Program Manager" OR "OSS Program Manager" OR '
        '"Telecom Program Manager" OR "Telecom Delivery Manager" OR '
        '"Telecom Project Manager" OR "Telecom Transformation" OR '
        '"Billing Program Manager" OR "Billing Transformation" OR '
        '"Revenue Management" OR "Telecom Delivery Director")'
    ),
}

ROLE_QUERY_BODIES = {
    name: f"site:linkedin.com/posts/ {titles} {_HIRING} {_CV}"
    for name, titles in _TITLE_GROUPS.items()
}
ROLE_QUERY_BODIES.update(CUSTOM_QUERY_BODIES)
# Cards whose saved pages must go to Script 6's inbox instead of the project root.
SEPARATE_FOLDER_CARDS: set[str] = set()


# Per-person replacement for the default hiring clause (people not listed here use _PROFILE_HIRING).
_PROFILE_CLAUSE_OVERRIDES = {
    "Tamer Omar": '("program manager" OR "project manager")',
}


def profile_query(person: str) -> str:
    clause = _PROFILE_CLAUSE_OVERRIDES.get(person, _PROFILE_HIRING)
    return f'site:linkedin.com/posts "{person}" {clause}'


def build_search_url(role_name: str, after: str, before: str) -> str:
    person = PROFILE_CARDS.get(role_name)
    if person:
        # No after:/before: here - see PROFILE_CARDS note. Uses Google's time filter instead.
        return ("https://www.google.com/search?q=" + quote_plus(profile_query(person))
                + f"&tbs=qdr:{PROFILE_PERIOD}")
    body = ROLE_QUERY_BODIES.get(role_name)
    if body is None:
        body = (
            f'site:linkedin.com/posts/ "{role_name}" {_HIRING} {_CV}'
        )
    query = f"{body} after:{after} before:{before}"
    return "https://www.google.com/search?q=" + quote_plus(query)


# --- Card performance (shown as a colour badge on each dashboard card) -------------
# Rating rules (change here if you want stricter / looser colours):
MIN_POSTS_FOR_GOOD = 20      # fewer posts than this across all saved pages -> red "Skip"
MIN_USABLE_PER_100 = 5.0     # usable emails (sent + pending) per 100 posts below this -> amber
ARCHIVE_HTML = ROOT / "archive" / "LinkedIn-Post_HTML"


def card_performance(conn) -> dict[str, dict]:
    """
    Per-card history built from previously saved Google result pages.
    Each saved page records the search URL; the title group in it identifies the card.
    Post counts come from processed_html_files, email counts from email_queue.
    """
    card_by_file: dict[str, str] = {}
    for folder in (ARCHIVE_HTML, ROOT, SCRIPT_DIR):
        if not folder.is_dir():
            continue
        for path in folder.glob("LinkedIn-Post*.html"):
            try:
                with path.open(encoding="utf-8", errors="ignore") as fh:
                    head = fh.read(2000)
            except OSError:
                continue
            m = re.search(r"url:\s*(\S+)", head)
            if not m:
                continue
            query = parse_qs(urlparse(m.group(1)).query).get("q", [""])[0]
            for name, titles in _TITLE_GROUPS.items():
                if titles in query:
                    card_by_file[path.name.lower()] = name
                    break
            else:
                for name, person in PROFILE_CARDS.items():
                    if f'"{person}"' in query and _PROFILE_HIRING in query:
                        card_by_file[path.name.lower()] = name
                        break

    stats = {
        name: {"files": 0, "posts": 0, "queued": 0, "sent": 0, "pending": 0}
        for name, _ in ROLES
    }
    for row in conn.execute("SELECT filename, posts_found FROM processed_html_files"):
        card = card_by_file.get((row["filename"] or "").lower())
        if card in stats:
            stats[card]["files"] += 1
            stats[card]["posts"] += int(row["posts_found"] or 0)
    for row in conn.execute("SELECT source_file, status FROM email_queue"):
        card = card_by_file.get((row["source_file"] or "").lower())
        if card in stats:
            stats[card]["queued"] += 1
            if row["status"] in ("sent", "pending"):
                stats[card][row["status"]] += 1
    return stats


def rate_card(s: dict | None, is_profile: bool = False) -> tuple[str, str, str]:
    """Return (level, badge text, detail text). Level: new / red / amber / green.
    Profile cards naturally return few posts, so the 'very few results' rule is not applied to them."""
    if not s or s["files"] == 0:
        return "new", "New - no data yet", "No saved pages for this card yet."
    usable = s["sent"] + s["pending"]
    detail = (
        f"Pages saved: {s['files']} | Posts found: {s['posts']} | "
        f"Emails queued: {s['queued']} | Usable (sent or pending): {usable}"
    )
    if s["posts"] == 0:
        return "red", "SKIP - no results", detail
    if s["posts"] < MIN_POSTS_FOR_GOOD and not is_profile:
        return "red", "SKIP - very few results", detail
    per_100 = 100.0 * usable / s["posts"]
    if per_100 < MIN_USABLE_PER_100:
        return "amber", "Low yield", detail
    return "green", "Good yield", detail


def build_html(
    after: date,
    before_exclusive: date,
    display_start: date,
    display_end: date,
    perf: dict[str, dict] | None = None,
) -> str:
    after_s = after.isoformat()
    before_s = before_exclusive.isoformat()
    display = f"{display_start.strftime('%d %b %Y')} - {display_end.strftime('%d %b %Y')}"
    perf = perf or {}

    cards = []
    for index, (name, desc) in enumerate(ROLES, start=1):
        url = build_search_url(name, after_s, before_s)
        label = f"{index}. {name}"
        level, badge, detail = rate_card(perf.get(name), name in PROFILE_CARDS)
        tip = f"{badge} - {detail}"
        if name in PROFILE_CARDS:
            tip += " | Uses Google's 'Past week' filter, not the date range above."
        if name in SEPARATE_FOLDER_CARDS:
            label += " - save to folder 06"
            tip = ("Save these pages into 06_TPO_Campus_Contacts\\inbox, NOT the project root "
                   "(Script 2 would email them a job application). Then run Script 6.")
        cards.append(
            f"""    <a class="card {level}" href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer" title="{escape(tip, quote=True)}">
      <div class="role">{escape(label)}</div>
      <span class="open">Search Google &#8599;</span>
    </a>"""
        )
    cards_html = "\n".join(cards)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LinkedIn Recruitment Search Dashboard</title>
<!-- Generated {escape(now_iso())} | after:{escape(after_s)} before:{escape(before_s)} -->
<style>
:root {{ color-scheme:light; --ink:#172033; --muted:#667085; --line:#e5e7eb; --blue:#2563eb; --bg:#f5f7fb; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:32px 18px; background:var(--bg); color:var(--ink); font:16px/1.5 "Segoe UI",Arial,sans-serif; }}
main {{ max-width:900px; margin:0 auto; }}
header {{ margin-bottom:24px; }}
h1 {{ margin:0 0 8px; font-size:28px; }}
.sub {{ color:var(--muted); margin:0; }}
.date {{ display:inline-block; margin-top:16px; padding:8px 12px; background:#eaf1ff; border-radius:8px; color:#1d4ed8; font-weight:600; }}
.hint {{ margin:18px 0 24px; color:var(--muted); font-size:14px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:14px; }}
a.card {{ display:block; padding:20px; background:#fff; border:1px solid var(--line); border-radius:12px; color:inherit; text-decoration:none; box-shadow:0 2px 8px rgba(16,24,40,.04); transition:transform .12s ease,border-color .12s ease; }}
a.card:hover {{ transform:translateY(-2px); border-color:#93b4ff; }}
.role {{ font-size:18px; font-weight:700; margin-bottom:6px; }}
.desc {{ color:var(--muted); font-size:14px; }}
.open {{ display:inline-block; margin-top:14px; color:var(--blue); font-weight:600; font-size:14px; }}
a.card {{ padding:12px 16px; border-left-width:8px; }}
a.card .role {{ font-size:16px; margin-bottom:2px; }}
a.card .open {{ margin-top:4px; }}
a.card.red {{ border-left-color:#d92d20; background:#fee4e2; }}
a.card.amber {{ border-left-color:#f79009; background:#fef0c7; }}
a.card.green {{ border-left-color:#12b76a; background:#d1fadf; }}
a.card.new {{ border-left-color:#6172f3; background:#e0eaff; }}
footer {{ margin-top:24px; color:var(--muted); font-size:13px; }}
code {{ background:#eef0f4; padding:2px 5px; border-radius:4px; }}
</style>
</head>
<body>
<main>
<header>
<h1>LinkedIn Recruitment Search</h1>
<p class="sub">{len(ROLES)} targeted Google searches for LinkedIn hiring posts asking candidates to email a CV or resume.</p>
<div class="date">Date filter: {escape(display)}</div>
</header>
<p class="hint">Each card opens Google search results in a new Edge tab. Searches are restricted to LinkedIn post URLs and combine role-title, hiring, and CV/contact language. Save result pages as <code>LinkedIn-Post (....).html</code> into the project root folder (or the Script 1 folder).<br>
Colors come from your past results: <strong style="color:#b42318">red</strong> = skip (very few results), <strong style="color:#b54708">amber</strong> = low yield, <strong style="color:#067647">green</strong> = good yield, <strong style="color:#3538cd">blue</strong> = new, no data yet. Hover a card for its numbers.<br>
<strong>Profile:</strong> cards search one recruiter by name and use Google's <em>Past week</em> filter, not the date range above, so they can repeat posts from earlier runs.</p>
<section class="cards">
{cards_html}
</section>
<footer>Extract and verify email addresses from the posts after discovery. Google may also display an indexed date that differs from the actual LinkedIn publication date.</footer>
</main>
</body>
</html>
"""


def build_ps1(display: str, after_s: str, before_s: str) -> str:
    """Thin launcher — HTML is already written beside this script."""
    edge = str(find_edge_path()).replace('"', '`"')
    return f"""# LinkedIn Recruitment Search Dashboard launcher
# Auto-generated by 01_Generate_Search_Date_Range/generate_search_date_range.py
# Generated at: {now_iso()}
# Date filter (inclusive): {display}
# Google after: {after_s}  before: {before_s}

$ErrorActionPreference = "Stop"

# CHANGE THIS PATH if necessary:
$EdgePath = "{edge}"

$htmlPath = Join-Path $PSScriptRoot "{OUT_HTML}"
$displayRange = "{display}"

if (-not (Test-Path -LiteralPath $htmlPath)) {{
    throw "Dashboard HTML not found: $htmlPath`nRun generate_search_date_range.py (or the Script 1 launcher) first."
}}

if (-not (Test-Path -LiteralPath $EdgePath)) {{
    throw "Microsoft Edge was not found at: $EdgePath`nEdit the `$EdgePath value near the top of this script to match your Edge installation."
}}

Start-Process -FilePath $EdgePath -ArgumentList ("`"" + $htmlPath + "`"")

Write-Host "Dashboard: $htmlPath"
Write-Host "Date range: $displayRange"
Write-Host "Opened using: $EdgePath"
"""


def build_bat() -> str:
    return f"""@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0{OUT_PS1}"
if errorlevel 1 (
  echo.
  echo If Edge path is incorrect, edit the $EdgePath variable near the top of the PS1 file.
  pause
)
endlocal
"""


def write_outputs(html_text: str, ps1_text: str, bat_text: str) -> None:
    """Overwrite HTML/PS1/BAT in the script folder and mirror to project root."""
    for folder in (SCRIPT_DIR, ROOT):
        html_path = folder / OUT_HTML
        ps1_path = folder / OUT_PS1
        bat_path = folder / OUT_BAT
        html_path.write_text(html_text, encoding="utf-8")
        # BOM so Windows PowerShell 5.x parses the .ps1 as UTF-8
        ps1_path.write_text(ps1_text, encoding="utf-8-sig")
        bat_path.write_text(bat_text, encoding="utf-8")
        print(f"Wrote {html_path}")
        print(f"Wrote {ps1_path}")
        print(f"Wrote {bat_path}")


def dates_from_last_run(conn) -> tuple[list[date], date, date] | None:
    row = conn.execute(
        """
        SELECT after_date, before_date, dates_json
        FROM search_runs
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    if not row:
        return None
    try:
        date_list = [date.fromisoformat(x) for x in json.loads(row["dates_json"])]
    except (TypeError, ValueError, json.JSONDecodeError):
        date_list = []
    if not date_list:
        after = date.fromisoformat(row["after_date"])
        before_exclusive = date.fromisoformat(row["before_date"])
        cur = after + timedelta(days=1)
        while cur < before_exclusive:
            date_list.append(cur)
            cur += timedelta(days=1)
    if not date_list:
        return None
    # Google's after: INCLUDES its date, before: EXCLUDES it. Recompute from the covered
    # days (older DB rows stored after = first day - 1, which re-searched one extra day).
    after = date_list[0]
    before_exclusive = date_list[-1] + timedelta(days=1)
    return date_list, after, before_exclusive


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate LinkedIn Google-search HTML/PS1/BAT (always overwrites)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the date plan without writing files or updating the DB.",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Generate files only; do not launch the generated PS1.",
    )
    parser.add_argument(
        "--force-reset-window",
        action="store_true",
        help="Forget covered dates that fall inside today's 5-day window.",
    )
    args = parser.parse_args()

    today = date.today()
    window = window_dates(today)
    print(f"Today: {today.isoformat()}")
    print(
        "5-day window (excl. today): "
        + ", ".join(d.strftime("%d %b %Y") for d in window)
    )

    conn = connect_db()
    if args.force_reset_window:
        for d in window:
            conn.execute(
                "DELETE FROM covered_search_dates WHERE search_date = ?",
                (d.isoformat(),),
            )
        conn.commit()
        print("Cleared covered flags for the current window.")

    uncovered = uncovered_dates(conn, today)
    covered_in_window = [d for d in window if d not in uncovered]
    if covered_in_window:
        print(
            "Already covered: "
            + ", ".join(d.strftime("%d %b %Y") for d in covered_in_window)
        )

    mark_new = True
    if uncovered:
        dates = uncovered
        first = dates[0]
        last = dates[-1]
        after = first  # Google after: is inclusive
        before_exclusive = last + timedelta(days=1)  # before: is exclusive
        print(
            "Will generate for NEW uncovered dates: "
            + ", ".join(d.strftime("%d %b %Y") for d in dates)
            + f" ({len(dates)} day(s))"
        )
    else:
        print(
            "No uncovered dates in the window — still regenerating/overwriting "
            "HTML + Open-LinkedIn-Recruitment-Search.ps1/.bat from the last run "
            "(or the full window if no prior run)."
        )
        mark_new = False
        last_run = dates_from_last_run(conn)
        if last_run:
            dates, after, before_exclusive = last_run
            first, last = dates[0], dates[-1]
            print(
                "Reusing last run dates: "
                + ", ".join(d.strftime("%d %b %Y") for d in dates)
            )
        else:
            dates = list(window)
            first, last = dates[0], dates[-1]
            after = first  # Google after: is inclusive
            before_exclusive = last + timedelta(days=1)  # before: is exclusive
            print(
                "No prior run in DB — using full window: "
                + ", ".join(d.strftime("%d %b %Y") for d in dates)
            )

    display = f"{first.strftime('%d %b %Y')} - {last.strftime('%d %b %Y')}"

    try:
        perf = card_performance(conn)
    except Exception as exc:  # noqa: BLE001 - badges are optional; never block generation
        print(f"(Card performance badges skipped: {exc})")
        perf = {}
    if perf:
        print("Card performance (from past saved pages):")
        for index, (name, _desc) in enumerate(ROLES, start=1):
            level, badge, _detail = rate_card(perf.get(name), name in PROFILE_CARDS)
            s = perf.get(name) or {}
            print(f"  {index:>2}. {name:<40} [{level.upper():<5}] {badge}"
                  f" (posts={s.get('posts', 0)}, queued={s.get('queued', 0)})")

    if args.dry_run:
        print(f"DRY RUN after:{after.isoformat()} before:{before_exclusive.isoformat()}")
        print(f"Would overwrite in: {SCRIPT_DIR}")
        print(f"Would overwrite in: {ROOT}")
        return 0

    run_id = new_run_id()
    html = build_html(after, before_exclusive, first, last, perf)
    ps1 = build_ps1(display, after.isoformat(), before_exclusive.isoformat())
    bat = build_bat()
    write_outputs(html, ps1, bat)

    conn.execute(
        """
        INSERT INTO search_runs(run_id, created_at, after_date, before_date, dates_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            run_id,
            now_iso(),
            after.isoformat(),
            before_exclusive.isoformat(),
            json.dumps([d.isoformat() for d in dates]),
        ),
    )
    conn.commit()
    if mark_new:
        mark_dates_covered(conn, dates, run_id)
        print(f"Recorded run {run_id} covering {len(dates)} new date(s).")
    else:
        print(f"Recorded rewrite run {run_id} (no new dates marked).")

    primary_ps1 = SCRIPT_DIR / OUT_PS1
    if not args.no_open:
        print(f"Launching dashboard via {primary_ps1} ...")
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(primary_ps1),
            ],
            check=False,
        )
        if result.returncode != 0:
            print(f"Launcher exited with code {result.returncode}")
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
