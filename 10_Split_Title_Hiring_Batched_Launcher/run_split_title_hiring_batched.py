"""
Script 10 - Script 9 with the hiring words split too, opened in batches of tabs.

Each query has ONE job title and ONE hiring word; the CV clause stays as in Script 1:
  "AI Program Manager" hiring        ("send CV" OR ... OR "apply here")
  "AI Program Manager" "looking for" ("send CV" OR ... OR "apply here")
  "AI Program Manager" opening       ("send CV" OR ... OR "apply here")

That is ~3x the tabs of Script 9, so they are not all opened at once: after every 8 result tabs
(--batch N) it beeps, you click SingleFile > "Save all tabs", the files are picked up, those tabs
are closed, it rests a random 2-4 minutes (BATCH_GAP), and then the next 8 are opened.

Script 7's file is loaded unchanged; only its plan builder and its tab loop are replaced here.
Same Edge profile, same SingleFile downloads folder, saved pages go to the project root for
Scripts 2 and 3. Run state and logs are kept in this folder.

Same keys and flags as Script 7, plus --batch N. --only "AI Program Manager" runs a single title.

--overnight (RUN_10N): nobody at the PC. SingleFile auto-save (right-click > Auto-save > all tabs)
saves each tab as it loads; there are no beeps; CAPTCHA / save waits are short; if a whole batch
produces no files (auto-save off) the run stops; the end question is answered by itself
(finished: mark the days covered; stopped early: do not).

Google block (soft block / CAPTCHA / page never loads): the tabs already open are saved first, then
Edge is closed and started fresh, 1-2 minute rest, and the blocked query is tried once more.
3 blocks in a row -> a 10-15 minute break instead.
The PC is kept awake while this script runs.
"""

from __future__ import annotations

import importlib.util
import random
import re
import sys
import time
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

BATCH_TABS = 8
BATCH_GAP = (120, 240)          # seconds of rest between batches (random), so the pattern looks human
BLOCK_STREAK = 3                # this many queries in a row not loading -> long break
BLOCK_REST = (600, 900)
RESTART_REST = (60, 120)        # rest after a block restarted the browser
OVERNIGHT_WAIT = 180            # --overnight: seconds to wait for a CAPTCHA / for a batch's files
OVERNIGHT = False

TERM_RE = re.compile(r'"[^"]+"|[^\s()]+')


def split_terms(group: str) -> list[str]:
    """'("AI Director" OR CTO)' -> ['"AI Director"', 'CTO']"""
    return [t for t in TERM_RE.findall(group) if t.upper() != "OR"]


def build_plan(s1, conn, after: date, before_excl: date, pages: int, include_red: bool, only: str,
               only_cards: tuple[str, ...] = ()):
    perf = s1.card_performance(conn)
    after_s, before_s = after.isoformat(), before_excl.isoformat()
    hiring_words = split_terms(s1._HIRING)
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
            for title in split_terms(group):
                for word in hiring_words:
                    body = f"site:linkedin.com/posts/ {title} {word} {s1._CV}"
                    url = ("https://www.google.com/search?q="
                           + quote_plus(f"{body} after:{after_s} before:{before_s}"))
                    queries.append((f"{name} > {title.strip(chr(34))} + {word.strip(chr(34))}", url))

        for card, base in queries:
            if only and only.lower() not in card.lower():
                continue
            for page in range(1, pages + 1):
                url = base if page == 1 else f"{base}&start={(page - 1) * 10}"
                items.append(s7.Item(card, page, url))
    return items, notes


def console_key() -> str:
    try:
        import msvcrt
    except ImportError:
        return ""
    if not msvcrt.kbhit():
        return ""
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        if msvcrt.kbhit():
            msvcrt.getwch()
        return ""
    return ch.lower()


class BatchedRunner(s7.Runner):
    """Script 7's tab loop, but saves and closes the tabs after every BATCH_TABS result pages."""

    def close_batch_tabs(self) -> None:
        d = self.driver
        handles = list(d.window_handles)
        keep = handles[0]
        for h in handles[1:]:
            try:
                d.switch_to.window(h)
                d.close()
            except Exception:  # noqa: BLE001
                pass
        d.switch_to.window(keep)
        try:
            d.get("about:blank")
        except Exception:  # noqa: BLE001
            pass

    def drop_current_tab(self) -> bool:
        """Close the current (blocked / empty) tab so 'Save all tabs' does not save it.
        The last tab cannot be closed without closing the window, so it is blanked instead.
        Returns True when the remaining tab is blank and can be reused."""
        d = self.driver
        try:
            if len(d.window_handles) > 1:
                d.close()
                d.switch_to.window(d.window_handles[-1])
                return False
            d.get("about:blank")
            return True
        except Exception:  # noqa: BLE001
            return False

    def rest_between_batches(self, span: tuple[float, float] = BATCH_GAP, why: str = "before the next batch") -> None:
        """Random break. Late files are still picked up. [G] go now, [Q] quit -
        typed in this console window only, so typing elsewhere during the break is safe."""
        gap = random.uniform(*span)
        s7.log(f"   resting {gap / 60:.1f} min {why}   "
               "(in this window: [G] go now   [Q] quit)")
        end, last = time.time() + gap, time.time()
        while time.time() < end:
            self.scan()
            key = console_key()
            if key == "q":
                raise KeyboardInterrupt
            if key == "g":
                s7.log("   rest cut short - opening the next batch")
                return
            if time.time() - last >= 60:
                last = time.time()
                s7.log(f"   {(end - time.time()) / 60:.1f} min left")
            time.sleep(1)

    def save_open_batch(self, opened: list, batch_no: int, why: str = "") -> tuple[list, int]:
        """Wait until every open results tab is saved (Save all tabs / auto-save). Returns (new opened, batch_no)."""
        if not opened:
            return opened, batch_no
        s7.log(f"=== Batch {batch_no} complete{f' ({why})' if why else ''} ===")
        self.wait_for_batch(opened)
        self.stop_if_nothing_saved(opened)
        return [], batch_no + 1

    def restart_browser(self) -> None:
        """Close Edge completely and start a fresh session on the same profile (SingleFile and its
        auto-save setting are kept). The open tabs must be saved before this is called."""
        log = s7.log
        log("   closing the browser ...")
        try:
            self.driver.execute_cdp_cmd("Browser.close", {})
        except Exception:  # noqa: BLE001
            pass
        try:
            self.driver.quit()
        except Exception:  # noqa: BLE001
            pass
        for _ in range(60):
            if not s7.cdp_up():
                break
            time.sleep(0.5)
        else:
            log("   the browser did not close - carrying on with the same browser")
        time.sleep(3)
        for attempt in range(1, 4):
            try:
                s7.start_edge()
                self.driver = s7.attach()
                break
            except (SystemExit, Exception) as exc:  # noqa: BLE001
                log(f"   Edge did not start again (attempt {attempt}/3): {exc}")
                time.sleep(30)
        else:
            raise s7.BrowserGone()
        self.close_old_tabs()
        self.saw_soft_block = False
        log("   fresh browser ready")

    def run(self) -> None:
        log = s7.log
        first_tab = True
        opened: list = []
        batch_no = 1
        blocked: set[str] = set()
        retried: set[str] = set()
        streak = 0
        todo = [i for i in self.items if self.state.done.get(i.key) not in ("saved", "n/a", "empty")]
        log(f"{len(todo)} page(s) to do, {len(self.items) - len(todo)} already done in an earlier run of this window")
        log(f"Tabs are saved in batches of {BATCH_TABS}.")
        if todo:
            self.close_old_tabs()
        pending = list(todo)
        while pending:
            item = pending.pop(0)
            n = len(todo) - len(pending)
            if item.card in blocked:
                log(f"[{n}/{len(todo)}] {item.card} page {item.page}: left for the next run (an earlier page was not loaded)")
                continue
            open_it, reason = self.should_open_later_page(item)
            if not open_it:
                log(f"[{n}/{len(todo)}] {item.card} page {item.page}: skipped ({reason})")
                self.state.set(item.key, "n/a")
                self.remember_page(item, {"posts": 0, "next": False})
                continue
            log(f"[{n}/{len(todo)}] {item.card} - page {item.page}")
            self.open_tab(first_tab)
            first_tab = False
            from selenium.common.exceptions import TimeoutException
            try:
                self.driver.get(item.url)
            except TimeoutException:
                pass
            status, info = self.wait_for_results(item)
            if status == "quit":
                raise KeyboardInterrupt
            streak = 0 if status in ("results", "empty") else streak + 1
            if status == "results":
                self.remember_page(item, info)
                opened.append(item)
                self.result[item.key] = "opened"
                log(f"   results page ready ({info.get('posts', 0)} LinkedIn links"
                    f"{', has Next' if info.get('next') else ''}) - tab {len(opened)} of {BATCH_TABS} in batch {batch_no}")
            elif status == "empty":
                self.state.set(item.key, "empty")
                self.result[item.key] = "empty"
                self.remember_page(item, {"posts": 0, "next": False})
                log("   Accepted as genuinely empty"
                    + ("" if item.page == 1 else f" (page {item.page})")
                    + " - later pages for this query will be skipped")
                first_tab = self.drop_current_tab()
            else:
                kind = s7.classify(info) if info else ""
                google_block = kind in ("soft_block", "captcha") or status == "timeout"
                first_tab = self.drop_current_tab()
                if google_block:
                    log(f"   Google block ({kind or status}) - saving the open tabs, then restarting the browser")
                    opened, batch_no = self.save_open_batch(opened, batch_no, "before the browser restart")
                    self.restart_browser()
                    first_tab = True
                    if streak >= BLOCK_STREAK:
                        self.rest_between_batches(BLOCK_REST, f"- {streak} blocks in a row (Google is pushing back)")
                        streak = 0
                    else:
                        self.rest_between_batches(RESTART_REST, "after the browser restart")
                    if item.key not in retried:
                        retried.add(item.key)
                        log("   this query will be tried once more in the fresh browser")
                        pending.insert(0, item)
                        continue
                self.result[item.key] = status
                log(f"   skipped ({status}) - it will be tried again on the next run")
                blocked.add(item.card)
                if google_block:
                    continue

            if len(opened) >= BATCH_TABS:
                opened, batch_no = self.save_open_batch(opened, batch_no)
                self.close_batch_tabs()
                log(f"   batch {batch_no - 1} tabs closed")
                first_tab = True
                if pending:
                    self.rest_between_batches()
                continue

            if pending:
                lo, hi = s7.SOFT_BLOCK_COOLDOWN if self.saw_soft_block else self.delay
                pause = random.uniform(lo, hi)
                why = " (cooldown after soft block)" if self.saw_soft_block else ""
                log(f"   pause {pause:.0f}s{why}")
                end = time.time() + pause
                while time.time() < end:
                    self.scan()
                    if s7.poll_key() == "q":
                        raise KeyboardInterrupt
                    time.sleep(1)
        self.save_open_batch(opened, batch_no, "last")
        time.sleep(3)
        self.scan()

    def stop_if_nothing_saved(self, opened: list) -> None:
        if OVERNIGHT and not any(self.state.done.get(i.key) == "saved" for i in opened):
            s7.log(f"!!! No file arrived for any of the {len(opened)} tabs in this batch - SingleFile auto-save "
                   "looks OFF (right-click the SingleFile button > Auto-save > all tabs). Stopping.")
            raise KeyboardInterrupt


def auto_answer(prompt: str) -> str:
    """--overnight: answer the end-of-run question. Finished -> mark covered; stopped early -> do not."""
    answer = "n" if prompt.startswith("Stopped early") else "y"
    s7.log(f"{prompt}{answer}   (answered automatically: --overnight)")
    return answer


def keep_pc_awake() -> None:
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # CONTINUOUS | SYSTEM_REQUIRED
    except Exception:  # noqa: BLE001
        pass


def take_overnight_arg() -> None:
    global OVERNIGHT
    if "--overnight" in sys.argv:
        sys.argv.remove("--overnight")
        OVERNIGHT = True
        s7.alert_beep = lambda *a, **k: None
        s7.RESULT_TIMEOUT = OVERNIGHT_WAIT
        s7.BATCH_SAVE_WAIT = OVERNIGHT_WAIT
        s7.input = auto_answer
        s7.log("OVERNIGHT mode: no beeps, SingleFile auto-save must be ON, the end question is answered by itself.")


def take_batch_arg() -> None:
    global BATCH_TABS
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--batch" and i + 1 < len(args):
            BATCH_TABS = max(1, int(args[i + 1]))
            del sys.argv[i + 1:i + 3]
            return
        if a.startswith("--batch="):
            BATCH_TABS = max(1, int(a.split("=", 1)[1]))
            del sys.argv[i + 1]
            return


s7.build_plan = build_plan
s7.Runner = BatchedRunner

if __name__ == "__main__":
    take_batch_arg()
    take_overnight_arg()
    keep_pc_awake()
    sys.exit(s7.main())
