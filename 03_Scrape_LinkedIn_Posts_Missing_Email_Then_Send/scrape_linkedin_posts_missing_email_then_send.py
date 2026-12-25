"""
Script 3 — Open LinkedIn posts that had no email in the Google snippet.

Uses Microsoft Edge InPrivate (no LinkedIn login). Captures post text in ~2 seconds
before the login wall becomes a problem, appends everything for the day into one file,
queues any emails found, then sends up to 10 applications.

If this script already completed the Edge scrape for today, a re-run still opens any
*new* no-email posts found in remaining LinkedIn-Post*.html files; otherwise it only
sends more pending emails from today's queue.

After Script 3 finishes its HTML work (fresh scrape, incremental scrape, or skip),
processed LinkedIn-Post*.html files are moved to archive/LinkedIn-Post_HTML/.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.common import (  # noqa: E402
    ARCHIVE_HTML_DIR,
    MAX_EMAILS_PER_CYCLE,
    archive_processed_linkedin_post_html_files,
    connect_db,
    daily_scrape_path,
    emails_in_post,
    post_has_too_many_emails,
    internet_ok,
    list_linkedin_post_html_files,
    mark_scrape_day,
    now_iso,
    parse_linkedin_post_html,
    pending_count,
    queue_email,
    scrape_day_completed,
    send_limit_left,
    send_pending_cycle,
    sent_count,
    wait_for_internet,
)

SOURCE = "linkedin_scrape"
WAIT_SECONDS = 2.0
RESTART_EVERY = 10          # fresh Edge every N posts, so memory does not build up
SCRAPE_ERROR = "[SCRAPE ERROR]"
BROWSER_LOST = ("tab crashed", "invalid session id", "session deleted", "not connected to devtools",
                "disconnected", "no such window", "not reachable", "target window already closed",
                "out of memory")
CRASH_PAGE = ("This page is having a problem", "Error code: Out of Memory")


def collect_no_email_posts(conn) -> list[dict]:
    """Posts from processed/unprocessed HTML that have a LinkedIn URL but no snippet email."""
    files = list_linkedin_post_html_files()
    posts: list[dict] = []
    seen_urls: set[str] = set()

    for path in files:
        for result in parse_linkedin_post_html(path):
            if not result.url or result.emails:
                continue
            if result.url in seen_urls:
                continue
            seen_urls.add(result.url)
            posts.append(
                {
                    "url": result.url,
                    "title": result.title,
                    "snippet": result.snippet,
                    "source_file": result.source_file,
                }
            )
    return posts


def urls_already_in_day_file(out_path: Path) -> set[str]:
    """URLs scraped in this day file; posts whose scrape failed are left out so they are tried again."""
    if not out_path.exists():
        return set()
    text = out_path.read_text(encoding="utf-8", errors="ignore")
    urls: set[str] = set()
    for block in text.split("=" * 80):
        m = re.search(r"(?m)^URL:\s*(\S+)", block)
        if m and f"\n{SCRAPE_ERROR}" not in block:
            urls.add(m.group(1))
    return urls


def failed_posts_in_scrape_files(out_path: Path) -> list[dict]:
    """Posts whose scrape failed (e.g. Edge crashed) and that were never scraped since.
    Their HTML page may already be archived, so they are taken from the scrape files."""
    failed: dict[str, dict] = {}
    done: set[str] = set()
    for p in sorted(out_path.parent.glob("linkedin_posts_*.txt")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for block in text.split("=" * 80):
            fields = dict(re.findall(r"(?m)^(URL|TITLE|SOURCE_HTML):[ \t]*(.*)$", block))
            url = fields.get("URL", "").strip()
            if not url:
                continue
            if f"\n{SCRAPE_ERROR}" in block:
                failed[post_key(url)] = {"url": url, "title": fields.get("TITLE", "").strip(),
                                         "snippet": "", "source_file": fields.get("SOURCE_HTML", "").strip()}
            else:
                done.add(post_key(url))
    return [post for key, post in failed.items() if key not in done]


def post_key(url: str) -> str:
    return url.split("?")[0].rstrip("/").lower()


def urls_scraped_on_earlier_days(out_path: Path) -> set[str]:
    """Post keys already in other days' scrape files (Scripts 7/9/10 find the same posts again)."""
    keys: set[str] = set()
    for p in out_path.parent.glob("linkedin_posts_*.txt"):
        if p != out_path:
            keys |= {post_key(u) for u in urls_already_in_day_file(p)}
    return keys


def short_error(exc: Exception) -> str:
    """First line of the error, without the driver's stack dump."""
    msg = getattr(exc, "msg", None) or str(exc) or type(exc).__name__
    return f"{type(exc).__name__}: {msg.strip().splitlines()[0] if msg.strip() else ''}"


def browser_lost(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(m in text for m in BROWSER_LOST)


def scrape_posts_to_daily_file(
    posts: list[dict],
    out_path: Path,
    *,
    append: bool = False,
    on_post=None,
) -> tuple[int, list[dict]]:
    """Open each post in Edge InPrivate; write text; return (opened, extracted rows).
    on_post(row) is called right after each post, so its emails are queued even if the run is cut off."""
    from selenium import webdriver
    from selenium.webdriver.edge.options import Options

    options = Options()
    options.add_argument("--inprivate")
    options.add_argument("--disable-extensions")
    options.add_argument("--window-size=1200,900")
    options.add_experimental_option("excludeSwitches", ["enable-logging"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"# LinkedIn post scrape for {date.today().isoformat()}\n"
        f"# Started {now_iso()}\n"
        f"# Posts planned: {len(posts)}\n\n"
    )
    if append and out_path.exists():
        with out_path.open("a", encoding="utf-8") as fh:
            fh.write(
                f"\n# Continued scrape {now_iso()} — posts planned: {len(posts)}\n\n"
            )
    else:
        out_path.write_text(header, encoding="utf-8")

    extracted: list[dict] = []
    opened = 0

    def start_edge():
        d = webdriver.Edge(options=options)
        d.set_page_load_timeout(10)
        return d

    def restart_edge(d):
        try:
            d.quit()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)
        return start_edge()

    def read_post(d, url: str) -> str:
        try:
            d.get(url)
        except Exception as exc:  # noqa: BLE001
            if browser_lost(exc):
                raise
            print(f"    navigation warning: {short_error(exc)}")
        time.sleep(WAIT_SECONDS)
        text = d.find_element("tag name", "body").text
        if any(m in text for m in CRASH_PAGE):
            raise RuntimeError("tab crashed (Edge error page: out of memory)")
        return text

    def page_offline(text: str) -> bool:
        low = (text or "").lower()
        return any(m in low for m in (
            "can't reach this page", "can’t reach this page", "no internet",
            "err_internet_disconnected", "err_name_not_resolved", "err_connection",
            "dns_probe", "err_network_changed", "err_timed_out",
        ))

    print(f"Launching Edge InPrivate for {len(posts)} post(s)...")
    wait_for_internet(print)
    driver = start_edge()
    since_start = 0
    try:
        for i, post in enumerate(posts, start=1):
            url = post["url"]
            print(f"  [{i}/{len(posts)}] {url}")
            if since_start >= RESTART_EVERY:
                print(f"    (fresh Edge after {RESTART_EVERY} posts, to keep memory low)")
                driver, since_start = restart_edge(driver), 0
            body_text = ""
            attempt = 0
            while True:
                wait_for_internet(print)
                attempt += 1
                try:
                    body_text = read_post(driver, url)
                    if page_offline(body_text) and not internet_ok():
                        print("    internet down while reading the post - waiting, then reading it again")
                        wait_for_internet(print)
                        driver, since_start = restart_edge(driver), 0
                        attempt = 0
                        continue
                    opened += 1
                    since_start += 1
                    break
                except Exception as exc:  # noqa: BLE001
                    if not internet_ok():
                        print("    internet down - waiting, then reading this post again")
                        wait_for_internet(print)
                        driver, since_start = restart_edge(driver), 0
                        attempt = 0
                        continue
                    lost = browser_lost(exc)
                    if lost:
                        print(f"    Edge crashed ({short_error(exc)}) - starting a fresh Edge")
                        driver, since_start = restart_edge(driver), 0
                        if attempt == 1:
                            continue
                    body_text = f"{SCRAPE_ERROR} {short_error(exc)}"
                    print(f"    scrape failed (tried again on the next run): {short_error(exc)}")
                    break

            block = (
                f"{'=' * 80}\n"
                f"URL: {url}\n"
                f"TITLE: {post.get('title') or ''}\n"
                f"SOURCE_HTML: {post.get('source_file') or ''}\n"
                f"SCRAPED_AT: {now_iso()}\n"
                f"{'-' * 80}\n"
                f"{body_text}\n\n"
            )
            with out_path.open("a", encoding="utf-8") as fh:
                fh.write(block)

            emails = emails_in_post(post.get("title") or "", "", body_text)
            if post_has_too_many_emails(post.get("title") or "", "", body_text):
                print(f"    emails found: {emails} - more than two, post ignored")
                emails = []
            else:
                print(f"    emails found: {emails if emails else '(none)'}")
            row = {
                "url": url,
                "title": post.get("title") or "",
                "snippet": body_text or "",
                "source_file": post.get("source_file") or "",
                "emails": emails,
                "full_text": body_text,
            }
            extracted.append(row)
            if on_post:
                on_post(row)
    finally:
        try:
            driver.quit()
        except Exception:  # noqa: BLE001
            pass

    return opened, extracted


def queue_from_extracted(conn, extracted: list[dict], cycle_date: str) -> int:
    queued = 0
    for item in extracted:
        for email in item["emails"]:
            if queue_email(
                conn,
                email=email,
                source=SOURCE,
                source_file=item.get("source_file") or "",
                post_url=item.get("url") or "",
                title=item.get("title") or "",
                snippet=item.get("full_text") or item.get("snippet") or "",
                cycle_date=cycle_date,
            ):
                queued += 1
    return queued


def requeue_from_daily_file_if_needed(conn, out_path: Path, cycle_date: str, *, always: bool = False) -> int:
    """Re-parse the day file and queue its emails (an address already pending or sent is never queued twice).
    Normally only when nothing of this source is pending; always=True when resuming a cut-off run."""
    if not always and pending_count(conn, SOURCE) > 0:
        return 0
    if not out_path.exists():
        return 0

    text = out_path.read_text(encoding="utf-8", errors="ignore")
    blocks = text.split("=" * 80)
    queued = 0
    for block in blocks:
        if "URL:" not in block:
            continue
        url = ""
        title = ""
        source_file = ""
        lines = block.strip().splitlines()
        body_start = 0
        for idx, line in enumerate(lines):
            if line.startswith("URL:"):
                url = line[4:].strip()
            elif line.startswith("TITLE:"):
                title = line[6:].strip()
            elif line.startswith("SOURCE_HTML:"):
                source_file = line[12:].strip()
            elif line.startswith("-" * 20):
                body_start = idx + 1
                break
        body = "\n".join(lines[body_start:])
        if post_has_too_many_emails(title, "", body):
            continue
        for email in emails_in_post(title, "", body):
            if queue_email(
                conn,
                email=email,
                source=SOURCE,
                source_file=source_file,
                post_url=url,
                title=title,
                snippet=body,
                cycle_date=cycle_date,
            ):
                queued += 1
    if queued:
        print(f"Re-queued {queued} email(s) from existing day file {out_path.name}")
    return queued


def print_status(conn, cycle_date: str) -> None:
    print(
        f"Queue status [{SOURCE}] date={cycle_date}: "
        f"pending={pending_count(conn, SOURCE)} "
        f"sent_today={sent_count(conn, SOURCE, cycle_date)} "
        f"sent_total={sent_count(conn, SOURCE)}"
    )
    done = scrape_day_completed(conn, cycle_date)
    print(f"Edge scrape completed for today: {'YES' if done else 'NO'}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape LinkedIn posts missing emails (Edge InPrivate), then send applications."
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not send email.")
    parser.add_argument(
        "--scrape-only",
        action="store_true",
        help="Only scrape/queue; do not send.",
    )
    parser.add_argument(
        "--send-only",
        action="store_true",
        help="Skip Edge scrape; only send pending emails.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=MAX_EMAILS_PER_CYCLE,
        help=f"Max emails this cycle (default/hard cap {MAX_EMAILS_PER_CYCLE}).",
    )
    parser.add_argument(
        "--max-posts",
        type=int,
        default=0,
        help="Optional cap on how many LinkedIn URLs to open (0 = all).",
    )
    parser.add_argument(
        "--force-rescrape",
        action="store_true",
        help="Ignore today's completed-scrape flag and run Edge again (overwrites day file).",
    )
    args = parser.parse_args()

    conn = connect_db()
    cycle_date = date.today().isoformat()
    out_path = daily_scrape_path(cycle_date)
    print_status(conn, cycle_date)

    if not args.send_only:
        day_already_done = scrape_day_completed(conn, cycle_date)
        force = bool(args.force_rescrape)
        if force and day_already_done:
            print("Force-rescrape requested — running Edge again for today.")

        html_files_before = list_linkedin_post_html_files()
        posts = collect_no_email_posts(conn)
        have = {post_key(p["url"]) for p in posts}
        retry = [p for p in failed_posts_in_scrape_files(out_path) if post_key(p["url"]) not in have]
        if retry:
            print(f"Trying again {len(retry)} post(s) whose scrape failed earlier.")
            posts += retry
        append_scrape = False

        if not force:
            earlier = urls_scraped_on_earlier_days(out_path)
            found = len(posts)
            posts = [p for p in posts if post_key(p["url"]) not in earlier]
            if found != len(posts):
                print(f"Skipping {found - len(posts)} post(s) already scraped on an earlier day.")

        resuming = not force and not day_already_done and out_path.exists()
        if not force and out_path.exists():
            already_urls = urls_already_in_day_file(out_path)
            found = len(posts)
            posts = [p for p in posts if p["url"] not in already_urls]
            append_scrape = True
            if resuming:
                print(f"Carrying on from where the last run stopped: {found - len(posts)} post(s) "
                      f"already read today, {len(posts)} to go.")
                requeue_from_daily_file_if_needed(conn, out_path, cycle_date, always=True)
            elif not posts:
                print(
                    f"Scrape already completed for {cycle_date}. "
                    f"No new no-email posts in remaining HTML. Day file: {out_path}"
                )
                requeue_from_daily_file_if_needed(conn, out_path, cycle_date)

        if args.max_posts and args.max_posts > 0:
            posts = posts[: args.max_posts]

        if posts:
            mode = "incremental" if append_scrape else "fresh"
            print(
                f"Found {len(posts)} post(s) without snippet emails "
                f"({mode} Edge scrape)."
            )
            queued = 0

            def queue_now(row: dict) -> None:
                nonlocal queued
                queued += queue_from_extracted(conn, [row], cycle_date)

            opened, extracted = scrape_posts_to_daily_file(
                posts, out_path, append=append_scrape, on_post=queue_now
            )
            prior_opened = 0
            if append_scrape and day_already_done:
                row = conn.execute(
                    "SELECT posts_opened FROM linkedin_scrape_days WHERE scrape_date = ?",
                    (cycle_date,),
                ).fetchone()
                prior_opened = int(row["posts_opened"]) if row else 0
            mark_scrape_day(
                conn,
                scrape_date=cycle_date,
                output_file=str(out_path),
                posts_opened=prior_opened + opened,
            )
            print(
                f"Saved scrape to {out_path} (opened={opened}, "
                f"day_total={prior_opened + opened}). Newly queued emails={queued}."
            )
        elif not (day_already_done and not force):
            print("Every post was already read in the last run." if resuming
                  else "No no-email LinkedIn posts found in LinkedIn-Post*.html files.")
            mark_scrape_day(
                conn,
                scrape_date=cycle_date,
                output_file=str(out_path),
                posts_opened=0,
            )

        # Processed HTML must leave the root even when Edge was skipped.
        if html_files_before:
            print(
                f"Archiving processed LinkedIn-Post HTML file(s) "
                f"to {ARCHIVE_HTML_DIR.relative_to(ROOT)} ..."
            )
            moved = archive_processed_linkedin_post_html_files(conn)
            leftover = list_linkedin_post_html_files()
            print(f"Archived {len(moved)} processed file(s).")
            if leftover:
                print(
                    f"Left {len(leftover)} unprocessed HTML file(s) in place "
                    "(run Script 2 first to import them)."
                )
        else:
            print("No LinkedIn-Post HTML files left to archive.")

    print_status(conn, cycle_date)

    if args.scrape_only:
        print("Scrape-only mode — not sending.")
        return 0

    limit = send_limit_left(conn, SOURCE, max(1, min(int(args.limit), MAX_EMAILS_PER_CYCLE)))
    if limit:
        send_pending_cycle(
            conn,
            source=SOURCE,
            limit=limit,
            dry_run=args.dry_run,
        )
    print_status(conn, cycle_date)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
