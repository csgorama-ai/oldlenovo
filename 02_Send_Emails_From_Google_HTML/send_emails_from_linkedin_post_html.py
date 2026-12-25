"""
Script 2 — Queue and send job applications from saved Google HTML pages.

Looks for LinkedIn-Post*.html in the project root. New files are parsed once and
emails found in snippets are queued. Each run sends at most 10 pending emails
with a cooldown between sends. Re-running does not re-parse already processed HTML.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.common import (  # noqa: E402
    MAX_EMAILS_PER_CYCLE,
    connect_db,
    list_linkedin_post_html_files,
    now_iso,
    parse_linkedin_post_html,
    pending_count,
    post_has_too_many_emails,
    queue_email,
    send_limit_left,
    send_pending_cycle,
    sent_count,
)

SOURCE = "html_snippet"


def import_new_html(conn) -> dict:
    files = list_linkedin_post_html_files()
    if not files:
        print("No LinkedIn-Post*.html files found in the project folder.")
        return {"files_seen": 0, "files_new": 0, "queued": 0}

    queued = 0
    new_files = 0
    for path in files:
        exists = conn.execute(
            "SELECT 1 FROM processed_html_files WHERE filename = ?",
            (path.name,),
        ).fetchone()
        if exists:
            continue

        new_files += 1
        results = parse_linkedin_post_html(path)
        with_email = [r for r in results if r.emails]
        no_email = [r for r in results if not r.emails]
        file_queued = 0
        for result in with_email:
            if post_has_too_many_emails(result.title, result.snippet):
                print(
                    f"  skipped post with more than two email IDs: "
                    f"{(result.title or result.url)[:70]}"
                )
                continue
            for email in result.emails:
                if queue_email(
                    conn,
                    email=email,
                    source=SOURCE,
                    source_file=result.source_file,
                    post_url=result.url,
                    title=result.title,
                    snippet=result.snippet,
                    cycle_date=date.today().isoformat(),
                ):
                    file_queued += 1
                    queued += 1

        conn.execute(
            """
            INSERT INTO processed_html_files(
                filename, processed_at, posts_found, emails_found, no_email_found
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                path.name,
                now_iso(),
                len(results),
                sum(len(r.emails) for r in with_email),
                len(no_email),
            ),
        )
        conn.commit()
        print(
            f"  Imported {path.name}: posts={len(results)} "
            f"with_email={len(with_email)} no_email={len(no_email)} queued_new={file_queued}"
        )

    if new_files == 0:
        print(f"No new HTML files to import ({len(files)} already processed).")
    return {"files_seen": len(files), "files_new": new_files, "queued": queued}


def print_status(conn) -> None:
    today = date.today().isoformat()
    print(
        f"Queue status [{SOURCE}]: "
        f"pending={pending_count(conn, SOURCE)} "
        f"sent_today={sent_count(conn, SOURCE, today)} "
        f"sent_total={sent_count(conn, SOURCE)}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Send job-application emails from LinkedIn-Post*.html snippet emails."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Import/queue as usual but do not actually send mail.",
    )
    parser.add_argument(
        "--import-only",
        action="store_true",
        help="Parse new HTML into the queue; do not send.",
    )
    parser.add_argument(
        "--send-only",
        action="store_true",
        help="Skip HTML import; only send pending emails from prior imports.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=MAX_EMAILS_PER_CYCLE,
        help=f"Max emails this cycle (default {MAX_EMAILS_PER_CYCLE}).",
    )
    args = parser.parse_args()

    conn = connect_db()
    print_status(conn)

    if not args.send_only:
        print("Importing new LinkedIn-Post HTML files...")
        import_new_html(conn)
        print_status(conn)

    if args.import_only:
        print("Import-only mode — not sending.")
        return 0

    limit = send_limit_left(conn, SOURCE, max(1, min(int(args.limit), MAX_EMAILS_PER_CYCLE)))
    if limit:
        send_pending_cycle(
            conn,
            source=SOURCE,
            limit=limit,
            dry_run=args.dry_run,
        )
    print_status(conn)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
