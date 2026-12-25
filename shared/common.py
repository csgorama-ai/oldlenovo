"""Shared paths, SQLite helpers, HTML parsing, and Gmail send utilities."""

from __future__ import annotations

import json
import os
import re
import smtplib
import socket
import sqlite3
import time
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import unescape
from pathlib import Path
from typing import Iterable, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
SCRAPED_DIR = DATA_DIR / "scraped_posts"
ARCHIVE_HTML_DIR = PROJECT_ROOT / "archive" / "LinkedIn-Post_HTML"
DB_PATH = DATA_DIR / "linkedin_recruitment.db"
EMAIL_CONFIG_PATH = PROJECT_ROOT / "email_config729.json"
CV_PATH = PROJECT_ROOT / "Profile Sandeep Dec.docx"
FROM_EMAIL = "jainsandeep729@gmail.com"

MAX_WINDOW_DAYS = 5
MAX_EMAILS_PER_CYCLE = 10
EMAIL_COOLDOWN_SECONDS = 60

EDGE_PATH_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
NOISE_EMAILS = {
    "csgorama@gmail.com",
    "example@example.com",
    "email@domain.com",
}
NOISE_EMAIL_SUFFIXES = (
    "@google.com",
    "@googlemail.com",
    "@gstatic.com",
    "@sentry.io",
)

ROLE_HINTS = (
    "Program Manager",
    "Project Manager",
    "Delivery Manager",
    "COO",
    "Director",
    "Chief Operating Officer",
)


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    emails: list[str]
    source_file: str


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SCRAPED_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_HTML_DIR.mkdir(parents=True, exist_ok=True)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# After a mobile daily limit, the link often stays up at about 64 kbps. Pause below 128 kbps.
SPEED_MIN_BYTES_PER_SEC = 16 * 1024
SPEED_TEST_BYTES = 32 * 1024
SPEED_TEST_TIMEOUT = 8
SPEED_OK_CACHE = 180
_speed_cache = {"at": 0.0, "ok": True, "bps": 0.0, "why": ""}


def connection_up() -> bool:
    """True when this PC can open a connection. Google is tried first, then a public DNS address."""
    for host in ("www.google.com", "1.1.1.1"):
        try:
            with socket.create_connection((host, 443), timeout=5):
                return True
        except OSError:
            pass
    return False


def _measure_download() -> tuple[bool, float, str]:
    """Download 32 KB and return (fast enough, bytes/sec, reason)."""
    url = f"https://speed.cloudflare.com/__down?bytes={SPEED_TEST_BYTES}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=SPEED_TEST_TIMEOUT) as resp:
            got = 0
            while got < SPEED_TEST_BYTES:
                chunk = resp.read(8192)
                if not chunk:
                    break
                got += len(chunk)
    except Exception as exc:  # noqa: BLE001
        elapsed = max(time.time() - started, 0.001)
        if connection_up():
            return False, 0.0, f"speed test did not finish ({type(exc).__name__})"
        return False, 0.0, "internet down"
    elapsed = max(time.time() - started, 0.001)
    bps = got / elapsed
    if got < SPEED_TEST_BYTES // 2:
        return False, bps, "speed test returned too little data"
    if bps < SPEED_MIN_BYTES_PER_SEC:
        return False, bps, "too slow"
    return True, bps, ""


def internet_ok() -> bool:
    """True when the connection is up and not dead slow. A good result is reused for 3 minutes."""
    now = time.time()
    if not connection_up():
        _speed_cache.update(at=now, ok=False, bps=0.0, why="internet down")
        return False
    if _speed_cache["ok"] and now - _speed_cache["at"] < SPEED_OK_CACHE:
        return True
    ok, bps, why = _measure_download()
    _speed_cache.update(at=now, ok=ok, bps=bps, why=why)
    return ok


def internet_pause_reason() -> str:
    if _speed_cache["why"] == "too slow" or (_speed_cache["bps"] and not _speed_cache["ok"]):
        kbps = _speed_cache["bps"] * 8 / 1000
        return f"internet is too slow ({kbps:.0f} kbps) - waiting for a usable speed"
    if not connection_up():
        return "the internet is down - waiting for it to come back"
    return "the internet is down or too slow - waiting for it to recover"


def wait_for_internet(log=print, stop=None) -> None:
    """Pause until the internet is up and faster than 128 kbps. Logs once a minute."""
    if internet_ok():
        return
    log(internet_pause_reason())
    start = last = time.time()
    while not internet_ok():
        if stop and stop():
            raise KeyboardInterrupt
        if time.time() - last >= 60:
            last = time.time()
            log(f"still waiting for the internet ({(time.time() - start) / 60:.0f} min)")
        time.sleep(15)
    kbps = _speed_cache["bps"] * 8 / 1000
    log(f"internet is usable again after {(time.time() - start) / 60:.0f} min ({kbps:.0f} kbps)")
    time.sleep(5)


def connect_db() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS covered_search_dates (
            search_date TEXT PRIMARY KEY,
            covered_at  TEXT NOT NULL,
            run_id      TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS search_runs (
            run_id      TEXT PRIMARY KEY,
            created_at  TEXT NOT NULL,
            after_date  TEXT NOT NULL,
            before_date TEXT NOT NULL,
            dates_json  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS processed_html_files (
            filename      TEXT PRIMARY KEY,
            processed_at  TEXT NOT NULL,
            posts_found   INTEGER NOT NULL DEFAULT 0,
            emails_found  INTEGER NOT NULL DEFAULT 0,
            no_email_found INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS email_queue (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            email         TEXT NOT NULL,
            email_norm    TEXT NOT NULL,
            source        TEXT NOT NULL,
            source_file   TEXT,
            post_url      TEXT,
            title         TEXT,
            snippet       TEXT,
            status        TEXT NOT NULL DEFAULT 'pending',
            created_at    TEXT NOT NULL,
            sent_at       TEXT,
            cycle_date    TEXT NOT NULL,
            error         TEXT,
            UNIQUE(email_norm, post_url)
        );

        CREATE TABLE IF NOT EXISTS linkedin_scrape_days (
            scrape_date   TEXT PRIMARY KEY,
            output_file   TEXT NOT NULL,
            posts_opened  INTEGER NOT NULL DEFAULT 0,
            completed_at  TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_email_queue_status
            ON email_queue(status, source, cycle_date);
        """
    )
    conn.commit()


def find_edge_path() -> Path:
    for path in EDGE_PATH_CANDIDATES:
        if path.exists():
            return path
    raise FileNotFoundError(
        "Microsoft Edge was not found. Edit EDGE_PATH_CANDIDATES in shared/common.py."
    )


def load_gmail_app_password(from_email: str = FROM_EMAIL) -> str:
    if not EMAIL_CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Missing email config: {EMAIL_CONFIG_PATH}\n"
            "Copy email_config729.json into this project folder."
        )
    data = json.loads(EMAIL_CONFIG_PATH.read_text(encoding="utf-8"))
    profiles = data.get("profiles") or data
    # Allow keys with or without spaces around colon style
    for key, value in profiles.items():
        if key.strip().lower() == from_email.lower():
            return str(value).replace(" ", "")
    raise KeyError(f"No app password found for {from_email} in {EMAIL_CONFIG_PATH}")


def is_noise_email(email: str) -> bool:
    e = email.strip().lower()
    if e in NOISE_EMAILS:
        return True
    if any(e.endswith(sfx) for sfx in NOISE_EMAIL_SUFFIXES):
        return True
    if e.endswith(".png") or e.endswith(".jpg"):
        return True
    return False


# --- Domain-ending check ---------------------------------------------------------------------------
# Catches a typo in the post where the next word is glued to the email, e.g. "hr@abc.comhttps" or
# "srodha@fynehand.inSrodha". The last part of the domain must be a real domain ending (official IANA list
# in shared/tlds.txt). If it is not, the part after a real ending is cut off; if nothing fits, the address
# is dropped. Common endings are tried first so "abc.co.inThanks" becomes ".in", not ".int".
TLD_FILE = Path(__file__).with_name("tlds.txt")
COMMON_TLDS = ("com", "net", "org", "info", "biz", "edu", "gov", "in", "co", "io", "ai", "ae", "uk", "us",
               "sa", "qa", "om", "kw", "bh", "ie", "au", "nz", "za", "ng", "ke", "sg", "my", "ph", "lk",
               "eg", "jo", "tr", "de", "fr", "nl", "eu", "ca", "jobs")
_TLDS: Optional[set[str]] = None


def _valid_tlds() -> set[str]:
    global _TLDS
    if _TLDS is None:
        try:
            _TLDS = {l.strip().lower() for l in TLD_FILE.read_text(encoding="ascii").splitlines()
                     if l.strip() and not l.startswith("#")}
        except OSError:
            _TLDS = set()          # list missing: check is skipped, behaviour as before
    return _TLDS


def fix_email_ending(email: str) -> Optional[str]:
    """Return the email with a glued-on word removed from the domain ending, or None if no valid ending."""
    tlds = _valid_tlds()
    local, _, domain = email.rpartition("@")
    head, _, last = domain.rpartition(".")
    if not tlds or not head or last.lower() in tlds:
        return email
    low = last.lower()
    candidates = [t for t in sorted(COMMON_TLDS, key=len, reverse=True) if low.startswith(t)]
    if not candidates:
        candidates = [low[:n] for n in range(len(low) - 1, 1, -1) if low[:n] in tlds]
    if not candidates:
        return None
    return f"{local}@{head}.{last[:len(candidates[0])]}"


def extract_emails(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in EMAIL_RE.findall(text or ""):
        # Strip trailing punctuation often glued in snippets
        cleaned = fix_email_ending(match.rstrip(".,;:)"))
        if not cleaned or cleaned.startswith("."):
            continue
        norm = cleaned.lower()
        if is_noise_email(cleaned) or norm in seen:
            continue
        seen.add(norm)
        found.append(cleaned)
    return found


def clean_html_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def window_dates(today: Optional[date] = None) -> list[date]:
    """Last MAX_WINDOW_DAYS calendar days excluding today."""
    today = today or date.today()
    return [today - timedelta(days=i) for i in range(MAX_WINDOW_DAYS, 0, -1)]


def uncovered_dates(conn: sqlite3.Connection, today: Optional[date] = None) -> list[date]:
    window = window_dates(today)
    rows = conn.execute("SELECT search_date FROM covered_search_dates").fetchall()
    covered = {r["search_date"] for r in rows}
    return [d for d in window if d.isoformat() not in covered]


def mark_dates_covered(conn: sqlite3.Connection, dates: Iterable[date], run_id: str) -> None:
    when = now_iso()
    for d in dates:
        conn.execute(
            """
            INSERT OR IGNORE INTO covered_search_dates(search_date, covered_at, run_id)
            VALUES (?, ?, ?)
            """,
            (d.isoformat(), when, run_id),
        )
    conn.commit()


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]


def parse_linkedin_post_html(path: Path) -> list[SearchResult]:
    """Parse a saved Google results page (LinkedIn-Post*.html)."""
    html = path.read_text(encoding="utf-8", errors="ignore")
    pattern = re.compile(
        r"<a[^>]*class=zReHs[^>]*href=(https://www\.linkedin\.com/posts/[^\s>]+)"
        r'[^>]*>.*?<h3[^>]*class="?LC20lb[^">]*"?[^>]*>(.*?)</h3>',
        re.S,
    )
    results: list[SearchResult] = []
    seen_urls: set[str] = set()

    for match in pattern.finditer(html):
        url = match.group(1).rstrip('"').split("#")[0]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        title = clean_html_text(match.group(2))
        window = html[match.end() : match.end() + 4000]
        sm = re.search(r'class="?VwiC3b[^">]*"?[^>]*>(.*?)</div>', window, re.S)
        snippet = clean_html_text(sm.group(1)) if sm else ""
        emails = extract_emails(f"{title} {snippet}")
        results.append(
            SearchResult(
                title=title,
                url=url,
                snippet=snippet,
                emails=emails,
                source_file=path.name,
            )
        )

    # Fallback: if card pattern fails, still harvest snippet emails + any post URLs
    if not results:
        snippets = re.findall(r'class="?VwiC3b[^">]*"?[^>]*>(.*?)</div>', html, re.S)
        urls = re.findall(r"(https://www\.linkedin\.com/posts/[^\s\"'<>]+)", html)
        urls = [u.split("#")[0] for u in urls]
        uniq_urls = list(dict.fromkeys(urls))
        for i, snip_html in enumerate(snippets):
            snippet = clean_html_text(snip_html)
            emails = extract_emails(snippet)
            url = uniq_urls[i] if i < len(uniq_urls) else ""
            results.append(
                SearchResult(
                    title="",
                    url=url,
                    snippet=snippet,
                    emails=emails,
                    source_file=path.name,
                )
            )
    return results


def list_linkedin_post_html_files(folder: Optional[Path] = None) -> list[Path]:
    """Find LinkedIn-Post*.html in the project root and the Script 1 folder."""
    if folder is not None:
        folders = [folder]
    else:
        folders = [
            PROJECT_ROOT,
            PROJECT_ROOT / "01_Generate_Search_Date_Range",
        ]
    files: list[Path] = []
    seen: set[str] = set()
    for folder in folders:
        if not folder.is_dir():
            continue
        for p in folder.iterdir():
            if not (p.is_file() and p.name.startswith("LinkedIn-Post") and p.suffix.lower() == ".html"):
                continue
            key = p.name.lower()
            if key in seen:
                continue
            # Skip tiny/placeholder stubs
            if p.stat().st_size < 1000:
                continue
            seen.add(key)
            files.append(p)
    return sorted(files, key=lambda p: p.stat().st_mtime)


def archive_linkedin_post_html_files(
    folder: Optional[Path] = None,
    *,
    archive_dir: Optional[Path] = None,
    only_filenames: Optional[Iterable[str]] = None,
) -> list[Path]:
    """
    Move LinkedIn-Post*.html into the archive folder.
    If folder is None, searches the project root and Script 1 folder.
    If only_filenames is set, only those basenames are moved.
    Returns destination paths. Name collisions get a timestamp suffix.
    """
    archive_dir = archive_dir or ARCHIVE_HTML_DIR
    ensure_dirs()
    archive_dir.mkdir(parents=True, exist_ok=True)

    allow = {name.lower() for name in only_filenames} if only_filenames is not None else None

    moved: list[Path] = []
    for src in list_linkedin_post_html_files(folder):
        if allow is not None and src.name.lower() not in allow:
            continue
        dest = archive_dir / src.name
        if dest.exists():
            stem = src.stem
            suffix = src.suffix
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            dest = archive_dir / f"{stem}__archived_{stamp}{suffix}"
        src.replace(dest)
        moved.append(dest)
        try:
            rel = dest.relative_to(PROJECT_ROOT)
        except ValueError:
            rel = dest
        print(f"  Archived: {src} -> {rel}")
    return moved


def archive_processed_linkedin_post_html_files(
    conn: sqlite3.Connection,
    *,
    archive_dir: Optional[Path] = None,
) -> list[Path]:
    """Move LinkedIn-Post*.html files that Script 2 already recorded as processed."""
    rows = conn.execute("SELECT filename FROM processed_html_files").fetchall()
    names = [r["filename"] if isinstance(r, sqlite3.Row) else r[0] for r in rows]
    if not names:
        return []
    return archive_linkedin_post_html_files(
        archive_dir=archive_dir,
        only_filenames=names,
    )


def guess_role(title: str, snippet: str) -> str:
    blob = f"{title} {snippet}"
    for role in ROLE_HINTS:
        if re.search(re.escape(role), blob, re.I):
            return role
    # Fallback: first meaningful words from title
    if title:
        return title.split("|")[0].strip()[:80] or "the open role"
    return "the open role"


def queue_email(
    conn: sqlite3.Connection,
    *,
    email: str,
    source: str,
    source_file: str = "",
    post_url: str = "",
    title: str = "",
    snippet: str = "",
    cycle_date: Optional[str] = None,
) -> bool:
    """Insert pending email if not already queued/sent for this URL. Returns True if inserted."""
    email_norm = email.strip().lower()
    cycle_date = cycle_date or date.today().isoformat()
    # One application per address: skip if already pending or sent
    existing = conn.execute(
        """
        SELECT 1 FROM email_queue
        WHERE email_norm = ? AND status IN ('pending', 'sent')
        LIMIT 1
        """,
        (email_norm,),
    ).fetchone()
    if existing:
        return False
    try:
        conn.execute(
            """
            INSERT INTO email_queue(
                email, email_norm, source, source_file, post_url, title, snippet,
                status, created_at, cycle_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                email.strip(),
                email_norm,
                source,
                source_file,
                post_url or "",
                title,
                snippet,
                now_iso(),
                cycle_date,
            ),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def pending_count(conn: sqlite3.Connection, source: Optional[str] = None) -> int:
    if source:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM email_queue WHERE status = 'pending' AND source = ?",
            (source,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM email_queue WHERE status = 'pending'"
        ).fetchone()
    return int(row["c"])


def sent_count(conn: sqlite3.Connection, source: Optional[str] = None, cycle_date: Optional[str] = None) -> int:
    clauses = ["status = 'sent'"]
    params: list[str] = []
    if source:
        clauses.append("source = ?")
        params.append(source)
    if cycle_date:
        clauses.append("cycle_date = ?")
        params.append(cycle_date)
    sql = "SELECT COUNT(*) AS c FROM email_queue WHERE " + " AND ".join(clauses)
    return int(conn.execute(sql, params).fetchone()["c"])


RUN_STARTED_ENV = "LINKEDIN_RUN_STARTED"   # set by shared/watchdog.py for every restart of one run


def send_limit_left(conn: sqlite3.Connection, source: str, limit: int) -> int:
    """The per-run limit minus what this run already sent before a watchdog restart."""
    started = os.environ.get(RUN_STARTED_ENV)
    if not started:
        return limit
    done = int(conn.execute(
        "SELECT COUNT(*) AS c FROM email_queue WHERE source = ? AND status = 'sent' AND sent_at >= ?",
        (source, started),
    ).fetchone()["c"])
    if done:
        print(f"{done} email(s) were already sent in this run before the restart; "
              f"{max(0, limit - done)} left of the {limit} per run.")
    return max(0, limit - done)


_SCRAPED_POSTS: dict[str, str] | None = None


def _post_url_key(url: str) -> str:
    return (url or "").split("#")[0].strip()


def scraped_post_text(post_url: str) -> str:
    """Full scraped LinkedIn post for this URL, from every day file."""
    global _SCRAPED_POSTS
    key = _post_url_key(post_url)
    if not key:
        return ""
    if _SCRAPED_POSTS is None:
        found: dict[str, str] = {}
        if SCRAPED_DIR.is_dir():
            for path in SCRAPED_DIR.glob("linkedin_posts_*.txt"):
                text = path.read_text(encoding="utf-8", errors="ignore")
                for block in text.split("=" * 80):
                    if "URL:" not in block:
                        continue
                    url = ""
                    for line in block.splitlines():
                        if line.startswith("URL:"):
                            url = _post_url_key(line[4:].strip())
                            break
                    if url:
                        found[url] = block
        _SCRAPED_POSTS = found
    return _SCRAPED_POSTS.get(key, "")


_POST_END_MARKERS = (
    "add a comment",
    "to view or add a comment",
    "more relevant posts",
    "more from this author",
)


def main_post_text(text: str) -> str:
    """Keep the post itself. Drop comments and other posts that LinkedIn shows underneath."""
    raw = text or ""
    low = raw.lower()
    cut = len(raw)
    for marker in _POST_END_MARKERS:
        found = low.find(marker)
        if 0 <= found < cut:
            cut = found
    return raw[:cut]


def emails_in_post(title: str, snippet: str, scraped: str = "") -> list[str]:
    """Unique email IDs in the post title and body, not in comments or neighbouring posts."""
    blob = "\n".join(
        part for part in (title or "", main_post_text(snippet or ""), main_post_text(scraped or "")) if part
    )
    found: list[str] = []
    seen: set[str] = set()
    for email in extract_emails(blob):
        norm = email.lower().lstrip(".")
        if norm in seen:
            continue
        seen.add(norm)
        found.append(email)
    return found


def post_has_too_many_emails(title: str, snippet: str, scraped: str = "") -> bool:
    return len(emails_in_post(title, snippet, scraped)) > 2


def full_job_post_text(row: sqlite3.Row) -> str:
    """Title, saved snippet, and the full scraped post when that post has been read."""
    parts = [
        row["title"] or "",
        row["snippet"] or "",
        scraped_post_text(row["post_url"] or ""),
    ]
    return "\n".join(part for part in parts if part)


def fetch_pending(
    conn: sqlite3.Connection,
    *,
    source: Optional[str] = None,
    limit: int = MAX_EMAILS_PER_CYCLE,
) -> list[sqlite3.Row]:
    if source:
        return conn.execute(
            """
            SELECT * FROM email_queue
            WHERE status = 'pending' AND source = ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (source, limit),
        ).fetchall()
    return conn.execute(
        """
        SELECT * FROM email_queue
        WHERE status = 'pending'
        ORDER BY id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def build_application_bodies(row: sqlite3.Row) -> tuple[str, str, str]:
    role = guess_role(row["title"] or "", row["snippet"] or "")
    subject = f"Application for {role}"
    snippet = (row["snippet"] or "").strip()
    if len(snippet) > 280:
        snippet = snippet[:277] + "..."

    text = (
        f"Dear Hiring Team,\n\n"
        f"I am applying for {role} as mentioned in your recent LinkedIn hiring post.\n\n"
    )
    if snippet:
        text += f"Referring to: {snippet}\n\n"
    if row["post_url"]:
        text += f"Post: {row['post_url']}\n\n"
    text += (
        "Please find my CV attached.\n\n"
        "Regards,\n"
        "Sandeep Jain\n"
    )

    html = (
        "<p>Dear Hiring Team,</p>"
        f"<p>I am applying for <strong>{_xml(role)}</strong> as mentioned in your "
        "recent LinkedIn hiring post.</p>"
    )
    if snippet:
        html += f"<p>Referring to: {_xml(snippet)}</p>"
    if row["post_url"]:
        html += f'<p>Post: <a href="{_xml(row["post_url"])}">{_xml(row["post_url"])}</a></p>'
    html += "<p>Please find my CV attached.</p><p>Regards,<br>Sandeep Jain</p>"
    return subject, text, html


def _xml(value: str) -> str:
    return (
        (value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def send_application_email(row: sqlite3.Row, app_password: str) -> None:
    if not CV_PATH.exists():
        raise FileNotFoundError(f"CV not found: {CV_PATH}")

    subject, text_body, html_body = build_application_bodies(row)
    msg = MIMEMultipart()
    msg["From"] = FROM_EMAIL
    msg["To"] = row["email"]
    msg["Subject"] = subject

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text_body, "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt)

    cv_bytes = CV_PATH.read_bytes()
    attachment = MIMEApplication(
        cv_bytes,
        _subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    attachment.add_header("Content-Disposition", "attachment", filename=CV_PATH.name)
    msg.attach(attachment)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=90) as server:
        server.login(FROM_EMAIL, app_password)
        server.sendmail(FROM_EMAIL, [row["email"]], msg.as_string())


def send_pending_cycle(
    conn: sqlite3.Connection,
    *,
    source: Optional[str] = None,
    limit: int = MAX_EMAILS_PER_CYCLE,
    cooldown_seconds: int = EMAIL_COOLDOWN_SECONDS,
    dry_run: bool = False,
    relevance_filter: bool = True,
) -> dict:
    # Pull a wider pending pool so non-IT skips can be replaced within the same cycle.
    pool_limit = max(limit * 10, 50) if relevance_filter else limit
    pending = fetch_pending(conn, source=source, limit=pool_limit)
    if not pending:
        print("No pending emails to send.")
        return {"attempted": 0, "sent": 0, "failed": 0, "skipped": 0}

    app_password = None if dry_run else load_gmail_app_password()
    sent = 0
    failed = 0
    skipped = 0
    reviewed = 0

    from .ai_relevance import classify_it_relevance

    print(
        f"Sending up to {limit} email(s)"
        + (f" from source={source}" if source else "")
        + (f" (scanning {len(pending)} pending)" if relevance_filter else "")
        + (f" with {cooldown_seconds}s cooldown" if limit > 1 else "")
        + (" [DRY RUN]" if dry_run else "")
        + (" [AI IT filter: NVIDIA→DeepSeek]" if relevance_filter else "")
        + "..."
    )

    for row in pending:
        if sent >= limit:
            break
        reviewed += 1
        title_preview = (row["title"] or "")[:60]
        print(f"  [{reviewed}] {row['email']} <- {title_preview}")

        if relevance_filter:
            scraped = scraped_post_text(row["post_url"] or "")
            if post_has_too_many_emails(row["title"] or "", row["snippet"] or "", scraped):
                reason = "not eligible: post has more than two email IDs"
                skipped += 1
                if dry_run:
                    print(f"    dry-run: would skip (not eligible): {reason}")
                else:
                    conn.execute(
                        "UPDATE email_queue SET status = 'skipped', error = ? WHERE id = ?",
                        (reason, row["id"]),
                    )
                    conn.commit()
                    print(f"    skipped (not eligible): {reason}")
                continue
            is_relevant, reason = classify_it_relevance(
                row["title"] or "",
                full_job_post_text(row),
            )
            if not is_relevant:
                skipped += 1
                # Leave as pending if the model itself failed (retry next cycle).
                if reason.lower().startswith("ai check failed"):
                    print(f"    left pending (AI unavailable): {reason[:160]}")
                    continue
                kind = "not eligible" if reason.lower().startswith("not eligible") else "non-IT"
                if dry_run:
                    print(f"    dry-run: would skip ({kind}): {reason[:160]}")
                else:
                    conn.execute(
                        "UPDATE email_queue SET status = 'skipped', error = ? WHERE id = ?",
                        (f"{kind}: {reason}"[:500], row["id"]),
                    )
                    conn.commit()
                    print(f"    skipped ({kind}): {reason[:160]}")
                continue

        while True:
            try:
                if dry_run:
                    print("    dry-run: would send (IT-relevant)")
                    sent += 1
                else:
                    wait_for_internet(print)
                    send_application_email(row, app_password)  # type: ignore[arg-type]
                    conn.execute(
                        "UPDATE email_queue SET status = 'sent', sent_at = ?, error = NULL WHERE id = ?",
                        (now_iso(), row["id"]),
                    )
                    conn.commit()
                    sent += 1
                    print("    sent")
                break
            except Exception as exc:  # noqa: BLE001 - record and continue cycle
                if not dry_run and not internet_ok():
                    print("    internet down during send - waiting, then trying this email again")
                    wait_for_internet(print)
                    continue
                failed += 1
                conn.execute(
                    "UPDATE email_queue SET status = 'failed', error = ? WHERE id = ?",
                    (str(exc)[:500], row["id"]),
                )
                conn.commit()
                print(f"    FAILED: {exc}")
                break

        if sent < limit and not dry_run:
            print(f"    cooling down {cooldown_seconds}s...")
            time.sleep(cooldown_seconds)

    remaining = pending_count(conn, source=source)
    print(
        f"Cycle done. sent={sent} skipped={skipped} failed={failed} "
        f"remaining_pending={remaining}"
    )
    return {
        "attempted": reviewed,
        "sent": sent,
        "failed": failed,
        "skipped": skipped,
        "remaining": remaining,
    }


def scrape_day_completed(conn: sqlite3.Connection, scrape_date: Optional[str] = None) -> bool:
    scrape_date = scrape_date or date.today().isoformat()
    row = conn.execute(
        "SELECT 1 FROM linkedin_scrape_days WHERE scrape_date = ?",
        (scrape_date,),
    ).fetchone()
    return row is not None


def mark_scrape_day(
    conn: sqlite3.Connection,
    *,
    scrape_date: str,
    output_file: str,
    posts_opened: int,
) -> None:
    conn.execute(
        """
        INSERT INTO linkedin_scrape_days(scrape_date, output_file, posts_opened, completed_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(scrape_date) DO UPDATE SET
            output_file = excluded.output_file,
            posts_opened = excluded.posts_opened,
            completed_at = excluded.completed_at
        """,
        (scrape_date, output_file, posts_opened, now_iso()),
    )
    conn.commit()


def daily_scrape_path(scrape_date: Optional[str] = None) -> Path:
    scrape_date = scrape_date or date.today().isoformat()
    ensure_dirs()
    return SCRAPED_DIR / f"linkedin_posts_{scrape_date}.txt"
