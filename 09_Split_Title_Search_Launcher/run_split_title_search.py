"""
Script 9 - Script 7 with every job title searched on its own.

Script 7 searches one card at a time, e.g.
  ("AI Program Manager" OR "AI Program Director" OR ...) (hiring ...) (send CV ...)
This script opens one query per title instead:
  "AI Program Manager" (hiring ...) (send CV ...)
  "AI Program Director" (hiring ...) (send CV ...)
Only the title list is split; the hiring and CV clauses stay exactly as in Script 1.

Script 7's file is loaded unchanged; only its plan builder is replaced here. Same Edge profile, same
SingleFile downloads folder, saved pages go to the project root for Scripts 2 and 3 as usual.
Run state and logs are kept in this folder so they do not mix with Script 7's.

Same keys and flags as Script 7. --only "AI Program Manager" runs a single title.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import quote_plus

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPT7 = ROOT / "07_Automated_Search_Launcher" / "run_search_and_save.py"

spec = importlib.util.spec_from_file_location("script7_base", SCRIPT7)
s7 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = s7
spec.loader.exec_module(s7)

s7.STATE_FILE = HERE / "run_state.json"
s7.LOG_DIR = HERE / "logs"
s7.REJECTED = HERE / "rejected"

TITLE_RE = re.compile(r'"[^"]+"|[^\s()]+')


def split_titles(group: str) -> list[str]:
    """'("AI Director" OR CTO)' -> ['"AI Director"', 'CTO']"""
    return [t for t in TITLE_RE.findall(group) if t.upper() != "OR"]


def build_plan(s1, conn, after: date, before_excl: date, pages: int, include_red: bool, only: str,
               only_cards: tuple[str, ...] = ()):
    perf = s1.card_performance(conn)
    after_s, before_s = after.isoformat(), before_excl.isoformat()
    items = []
    notes: list[str] = []
    wanted_profiles = [p for p in s7.INCLUDE_PROFILE_CARDS if p in s1.PROFILE_CARDS]
    for name, _desc in s1.ROLES:
        is_profile = name in s1.PROFILE_CARDS
        if is_profile and name not in wanted_profiles:
            continue
        if only_cards and name not in only_cards:
            continue
        if not include_red and not is_profile:
            if name in s7.SKIP_CARDS:
                notes.append(f"{name}: in SKIP_CARDS - skipped (use --include-skipped to run it)")
                continue
            level, badge, _ = s1.rate_card(perf.get(name), is_profile)
            pages_saved = (perf.get(name) or {}).get("files", 0)
            if level == "red" and pages_saved >= s7.MIN_PAGES_TO_JUDGE:
                notes.append(f"{name}: rated RED on {pages_saved} saved pages ({badge}) - skipped")
                continue

        group = s1._TITLE_GROUPS.get(name)
        if group is None:
            queries = [(name, s1.build_search_url(name, after_s, before_s))]
        else:
            queries = []
            for title in split_titles(group):
                body = f"site:linkedin.com/posts/ {title} {s1._HIRING} {s1._CV}"
                url = ("https://www.google.com/search?q="
                       + quote_plus(f"{body} after:{after_s} before:{before_s}"))
                queries.append((f"{name} > {title.strip(chr(34))}", url))

        for card, base in queries:
            if only and only.lower() not in card.lower():
                continue
            for page in range(1, pages + 1):
                url = base if page == 1 else f"{base}&start={(page - 1) * 10}"
                items.append(s7.Item(card, page, url))
    return items, notes


s7.build_plan = build_plan

if __name__ == "__main__":
    sys.exit(s7.main())
