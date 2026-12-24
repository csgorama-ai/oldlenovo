"""
Script 10 - Script 9 with the hiring words split too, opened in batches of tabs.

Each query has ONE job title and ONE hiring word; the CV clause stays as in Script 1:
  "AI Program Manager" hiring        ("send CV" OR ... OR "apply here")
  "AI Program Manager" "looking for" ("send CV" OR ... OR "apply here")
  "AI Program Manager" opening       ("send CV" OR ... OR "apply here")

That is ~3x the tabs of Script 9, so they are not all opened at once: after every 8 result tabs
(--batch N) it beeps, you click SingleFile > "Save all tabs", the files are picked up, those tabs
are closed, it rests a random 2-4 minutes (BATCH_GAP), and then the next 8 are opened.
Overnight, that rest between batches is 4 minutes.

Script 7's file is loaded unchanged; only its plan builder and its tab loop are replaced here.
Same Edge profile, same SingleFile downloads folder, saved pages go to the project root for
Scripts 2 and 3. Run state and logs are kept in this folder.

Same keys and flags as Script 7, plus --batch N. --only "AI Program Manager" runs a single title.

--overnight (RUN_10N): nobody at the PC. SingleFile auto-save (right-click > Auto-save > all tabs)
saves each tab as it loads; no beeps except 4 for a CAPTCHA (tick it within 2 min, or the query is
dropped as a Google block and the run carries on); short save waits; the end question is answered by
itself (finished: mark the days covered; stopped early: do not). Slower, more irregular pacing
(the whole night is available): 20-45 s between queries, 6 tabs per batch, 4-7 min between batches,
a 10-20 min break after every 8 batches, 2 min rest after a block.

What it does by itself (every mode):
- "No results" / soft block page: the query is NOT reloaded or tried again in this run. A control
  search that always has results is run: if it is blocked too, it is a Google block (below); if it
  works, the query is marked done (empty) and the run moves on.
- Google block (soft block / CAPTCHA / page never loads): the blocked query is DROPPED (not tried
  again, also not on a later run of the same days). The open tabs are saved first, Edge is closed,
  a 2 minute rest, then the script QUITS (exit code 5) and the watchdog (watchdog_10.py, used by every
  RUN_10 launcher) starts a new session that carries on with the NEXT query. Every Google-block wait
  is 2 minutes; it does not grow when the block continues.
  Blocked for 3 hours without a result -> stop.
- CAPTCHA: the query is dropped, Edge is closed, and the next session waits 2 minutes.
  After a CAPTCHA, or after several page-1 "no results" pages in a row, the rest of this window
  runs at a slower pace.
- Internet down or dead slow (under 128 kbps): pauses, keeps the current query, and carries on
  with that same query when the speed recovers. The query is not dropped.
- Edge crashes / hangs / will not close: Edge of the automation profile is restarted (killed if
  needed); the query is tried again. Many errors in a row -> stop.
- Google consent page: dismissed automatically.
- Overnight: tabs that were not saved are tried once more at the end; a whole batch with no file
  -> Edge is restarted; two such batches in a row -> auto-save is off -> stop.
- Script 7 / 9 / another Script 10 still running: waits until it has finished.
- The PC is kept awake while this script runs.
"""

from __future__ import annotations

import importlib.util
import json
import os
import random
import re
import subprocess
import sys
import time
import traceback
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPT7 = ROOT / "07_Automated_Search_Launcher" / "run_search_and_save.py"

spec = importlib.util.spec_from_file_location("script7_base", SCRIPT7)
s7 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = s7
spec.loader.exec_module(s7)

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from shared.common import internet_ok as _internet_ok  # noqa: E402
from shared.common import wait_for_internet as wait_for_internet_shared  # noqa: E402

s7.STATE_FILE = HERE / "run_state.json"
s7.LOG_DIR = HERE / "logs"
s7.REJECTED = HERE / "rejected"

BATCH_TABS = 8
BATCH_GAP = (120, 240)          # seconds of rest between batches (random), so the pattern looks human
BLOCK_STREAK = 3                # this many blocks in a row still waits the same 2 minutes
BLOCK_REST = (120, 120)         # Google-block wait; never longer than 2 minutes
RESTART_REST = (120, 120)       # rest after a block restarted the browser
GIVE_UP_BLOCKED = 3 * 3600      # blocked this long without a single result -> stop
MAX_ERRORS_IN_A_ROW = 6         # unexpected errors in a row -> stop
OVERNIGHT_WAIT = 180            # --overnight: seconds to wait for a page to load / for a batch's files
CAPTCHA_WAIT = 120              # --overnight: a CAPTCHA beeps 4 times; not ticked in this time -> Google block
CAPTCHA_BEEPS = 4
OVERNIGHT = False
# --overnight pacing: the whole night is available, so Google sees a slower, more irregular pattern
OVERNIGHT_BATCH_TABS = 6        # unless --batch N is given
OVERNIGHT_QUERY_GAP = (20, 45)  # seconds between queries (attended: Script 7's 8-20 s)
OVERNIGHT_BATCH_GAP = (240, 240)        # 4 min between batches
OVERNIGHT_LONG_BREAK_EVERY = 8          # after every 8th batch ...
OVERNIGHT_LONG_BREAK = (240, 240)       # ... the same 4 min rest
OVERNIGHT_SOFT_BLOCK_COOLDOWN = (120, 120)
OVERNIGHT_RESTART_REST = (120, 120)     # 2 min after a block, before the new session
# After a CAPTCHA the next session waits this long. A later CAPTCHA waits the same.
CAPTCHA_QUIET = 2 * 60
OVERNIGHT_GIVE_UP_BLOCKED = 6 * 3600
# After a CAPTCHA, or a run of empty first pages, the rest of this window is slower.
SLOW_QUERY_GAP = (20, 40)
SLOW_BATCH_TABS = 4
SLOW_BATCH_GAP = (240, 420)
OVERNIGHT_SLOW_QUERY_GAP = (45, 90)
OVERNIGHT_SLOW_BATCH_TABS = 3
OVERNIGHT_SLOW_BATCH_GAP = (240, 240)   # 4 min between batches, including after Google pushback
EMPTY_STREAK_WARN = 3           # page-1 "no results" in a row -> Google may be starting to push back
EMPTY_STREAK_REST = (2 * 60, 2 * 60)
OVERNIGHT_EMPTY_STREAK_REST = (2 * 60, 2 * 60)
CONTROL_REUSE = 15 * 60         # a control search that just worked is not repeated for this long
BATCH_SET = False               # --batch N given

OTHER_RUN_SCRIPTS = ("run_search_and_save.py", "run_split_title_search.py", "run_split_title_hiring_batched.py")
NET_ERROR_MARKERS = ("can't reach this page", "can\u2019t reach this page", "no internet", "err_internet_disconnected",
                     "err_name_not_resolved", "err_connection", "dns_probe", "err_network_changed",
                     "err_timed_out", "err_address_unreachable")
CONSENT_JS = """
for (const b of document.querySelectorAll('button, input[type=submit], div[role=button]')) {
  const t = (b.innerText || b.value || '').trim().toLowerCase();
  if (/^(reject all|accept all|i agree|agree)$/.test(t)) { b.click(); return t; }
}
return '';
"""

TERM_RE = re.compile(r'"[^"]+"|[^\s()]+')


EXIT_STOPPED = 3                # stopped on purpose (auto-save off, blocked / offline too long): do not restart
EXIT_CRASH = 4                  # crashed or too many errors: the watchdog may restart it
EXIT_RESTART = 5                # Google block: tabs saved, Edge closed, rested - start again from this query
BLOCK_FILE = HERE / "block_state.json"


def load_block_state(window_key: str) -> dict:
    """Block counters survive the quit-and-start-again after a Google block."""
    fresh = {"window": window_key, "streak": 0, "long_breaks": 0, "blocked_since": None, "hits": {},
             "captcha_streak": 0, "quiet_until": None, "slow": False}
    try:
        data = json.loads(BLOCK_FILE.read_text(encoding="utf-8"))
        if data.get("window") == window_key:
            return {**fresh, **data}
    except (OSError, ValueError):
        pass
    return fresh


def save_block_state(bs: dict) -> None:
    try:
        BLOCK_FILE.write_text(json.dumps(bs, indent=1), encoding="utf-8")
    except OSError:
        pass
STOP_RESTARTABLE: bool | None = None


class StopRun(KeyboardInterrupt):
    """Stop cleanly: Script 7's main() treats it like Q (what is saved stays, days are not marked)."""

    def __init__(self, *args, restartable: bool = False) -> None:
        super().__init__(*args)
        global STOP_RESTARTABLE
        STOP_RESTARTABLE = restartable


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


# =====================================================================================
# helpers
# =====================================================================================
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


def internet_ok() -> bool:
    return _internet_ok()


def is_net_error(info: dict) -> bool:
    url, text = (info.get("url") or "").lower(), (info.get("text") or "").lower()
    return url.startswith(("chrome-error:", "edge-error:")) or any(m in text for m in NET_ERROR_MARKERS)


def control_url(item_url: str) -> str:
    """A search that always has results, with the same dates as the query (to tell 'empty' from 'blocked')."""
    qs = parse_qs(urlparse(item_url).query)
    dates = " ".join(re.findall(r"\b(?:after|before):\S+", qs.get("q", [""])[0]))
    url = "https://www.google.com/search?q=" + quote_plus(f"site:linkedin.com/posts/ hiring {dates}".strip())
    if "tbs" in qs:
        url += "&tbs=" + qs["tbs"][0]
    return url


def _powershell(command: str, timeout: int = 60) -> str:
    try:
        return subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True,
                              text=True, timeout=timeout).stdout
    except Exception:  # noqa: BLE001
        return ""


def other_runs() -> list[str]:
    """Other search scripts (7 / 9 / 10, or the Campus copy) that use the automation browser."""
    out = _powershell("Get-CimInstance Win32_Process -Filter \"Name like 'python%' or Name='py.exe'\" | "
                      "ForEach-Object { \"$($_.ProcessId)|$($_.CommandLine)\" }")
    me = {os.getpid(), os.getppid()}
    hits = []
    for line in out.splitlines():
        pid, _, cmd = line.partition("|")
        if pid.strip().isdigit() and int(pid) not in me and any(s in cmd for s in OTHER_RUN_SCRIPTS):
            hits.append(next(s for s in OTHER_RUN_SCRIPTS if s in cmd))
    return hits


def wait_for_other_runs() -> None:
    start, last = time.time(), 0.0
    while True:
        running = other_runs()
        if not running:
            return
        if time.time() - last > 300:
            last = time.time()
            s7.log(f"Another search run is still using the browser ({', '.join(sorted(set(running)))}) - "
                   f"waiting for it to finish ({(time.time() - start) / 60:.0f} min so far)   [Q] quit")
        for _ in range(30):
            if console_key() == "q":
                raise SystemExit(1)
            time.sleep(1)


def kill_profile_edge() -> None:
    """End only the Edge processes of the automation profile (your normal Edge is not touched)."""
    prof = str(s7.PROFILE_DIR).replace("'", "''")
    _powershell("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
                f"Where-Object {{ $_.CommandLine -like '*{prof}*' }} | "
                "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")


_orig_classify = s7.classify
_orig_poll_key = s7.poll_key
_beep = s7.alert_beep
RUNNER = None
captcha_since: float | None = None


def classify(info: dict) -> str:
    global captcha_since
    kind = _orig_classify(info)
    if OVERNIGHT:
        if kind != "captcha":
            captcha_since = None
        elif captcha_since is None:
            captcha_since = time.time()
            s7.log(f"   >>> Google CAPTCHA - tick 'I'm not a robot' in the automation Edge within "
                   f"{CAPTCHA_WAIT // 60} min; otherwise this query is dropped and the run carries on")
            _beep(CAPTCHA_BEEPS)
    if kind in ("unknown", "loading") and is_net_error(info):
        return "soft_block"                  # leave the page quickly; the run loop checks the internet
    if kind == "consent" and RUNNER is not None:
        RUNNER.dismiss_consent()
    return kind


def poll_key() -> str:
    """--overnight: a CAPTCHA nobody ticked within CAPTCHA_WAIT counts as [S] skip (handled as a Google block)."""
    global captcha_since
    if captcha_since is not None and time.time() - captcha_since > CAPTCHA_WAIT:
        captcha_since = None
        s7.log(f"   CAPTCHA not ticked within {CAPTCHA_WAIT // 60} min - moving on")
        return "s"
    return _orig_poll_key()


s7.classify = classify
s7.poll_key = poll_key
s7.SOFT_BLOCK_AUTO_RELOADS = 0          # a soft-blocked query is never loaded a second time in the same run


# =====================================================================================
# the run
# =====================================================================================
class BatchedRunner(s7.Runner):
    """Script 7's tab loop, but saved and closed every BATCH_TABS result pages, and able to run unattended."""

    # ---- browser -------------------------------------------------------------------------------------------
    def dismiss_consent(self) -> None:
        now = time.time()
        if now - getattr(self, "_consent_at", 0.0) < 5:
            return
        self._consent_at = now
        try:
            clicked = self.driver.execute_script(CONSENT_JS)
            if clicked:
                s7.log(f"   Google consent page: clicked '{clicked}'")
        except Exception:  # noqa: BLE001
            pass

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

    def restart_browser(self) -> None:
        """Close Edge completely and start a fresh session on the same profile (SingleFile and its
        auto-save setting are kept). The open tabs must be saved before this is called."""
        log = s7.log
        self.close_browser()
        for attempt in range(1, 4):
            try:
                s7.start_edge()
                self.driver = s7.attach()
                break
            except (SystemExit, Exception) as exc:  # noqa: BLE001
                log(f"   Edge did not start again (attempt {attempt}/3): {str(exc).splitlines()[0][:150] if str(exc) else exc!r}")
                kill_profile_edge()
                time.sleep(30)
        else:
            raise s7.BrowserGone()
        self.close_old_tabs()
        self.saw_soft_block = False
        self.first_tab = True
        log("   fresh browser ready")

    def close_browser(self) -> None:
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
        if not self._wait_cdp_down(30):
            log("   the browser did not close - ending the automation Edge processes")
            kill_profile_edge()
            self._wait_cdp_down(30)
        time.sleep(3)

    @staticmethod
    def _wait_cdp_down(seconds: float) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            if not s7.cdp_up():
                return True
            time.sleep(0.5)
        return False

    # ---- waiting -------------------------------------------------------------------------------------------
    def rest_between_batches(self, span: tuple[float, float] = BATCH_GAP, why: str = "before the next batch") -> None:
        """Random break. Late files are still picked up. [G] go now, [Q] quit -
        typed in this console window only, so typing elsewhere during the break is safe."""
        gap = random.uniform(*span)
        self.log_progress()
        s7.log(f"   resting {gap / 60:.1f} min {why}   "
               "(in this window: [G] go now   [Q] quit)")
        end, last = time.time() + gap, time.time()
        while time.time() < end:
            self.scan()
            key = console_key()
            if key == "q":
                raise KeyboardInterrupt
            if key == "g":
                s7.log("   rest cut short")
                return
            if time.time() - last >= 60:
                last = time.time()
                s7.log(f"   {(end - time.time()) / 60:.1f} min left")
                self.log_progress()
            time.sleep(1)

    def wait_for_internet(self) -> None:
        wait_for_internet_shared(s7.log, stop=lambda: console_key() == "q")

    def batch_limit(self) -> int:
        if getattr(self, "bs", {}).get("slow"):
            slow = OVERNIGHT_SLOW_BATCH_TABS if OVERNIGHT else SLOW_BATCH_TABS
            return min(BATCH_TABS, slow)
        return BATCH_TABS

    def slow_down(self, why: str) -> None:
        if self.bs.get("slow"):
            return
        self.bs["slow"] = True
        save_block_state(self.bs)
        gap = OVERNIGHT_SLOW_QUERY_GAP if OVERNIGHT else SLOW_QUERY_GAP
        batch_gap = OVERNIGHT_SLOW_BATCH_GAP if OVERNIGHT else SLOW_BATCH_GAP
        batch_mins = (f"{batch_gap[0] // 60} min" if batch_gap[0] == batch_gap[1]
                      else f"{batch_gap[0] // 60}-{batch_gap[1] // 60} min")
        s7.log(f"   slower pace for the rest of this window ({why}): {gap[0]}-{gap[1]} s between queries, "
               f"{self.batch_limit()} tabs per batch, {batch_mins} between batches")

    def pause_between_queries(self) -> None:
        lo, hi = s7.SOFT_BLOCK_COOLDOWN if self.saw_soft_block else self.delay
        why = " (cooldown after soft block)" if self.saw_soft_block else ""
        if self.bs.get("slow"):
            slow_lo, slow_hi = OVERNIGHT_SLOW_QUERY_GAP if OVERNIGHT else SLOW_QUERY_GAP
            if slow_hi > hi:
                lo, hi = slow_lo, slow_hi
                why = " (slower pace after Google pushed back)"
        pause = random.uniform(lo, hi)
        s7.log(f"   pause {pause:.0f}s{why}")
        end = time.time() + pause
        while time.time() < end:
            self.scan()
            if s7.poll_key() == "q":
                raise KeyboardInterrupt
            time.sleep(1)

    # ---- saving --------------------------------------------------------------------------------------------
    def save_open_batch(self, why: str = "") -> bool:
        """Wait until every open results tab is saved (Save all tabs / auto-save).
        Returns False when not a single file arrived (overnight: auto-save off or SingleFile stuck)."""
        if not self.opened:
            return True
        s7.log(f"=== Batch {self.batch_no} complete{f' ({why})' if why else ''} ===")
        opened, self.opened, self.batch_no = self.opened, [], self.batch_no + 1
        self.wait_for_batch(opened)
        unsaved = [i for i in opened if self.state.done.get(i.key) != "saved"]
        if not OVERNIGHT:
            return True
        for i in unsaved:
            if i.key not in self.save_retried:
                self.save_retried.add(i.key)
                self.pending.append(i)
        if unsaved and len(unsaved) < len(opened):
            s7.log(f"   {len(unsaved)} tab(s) were not saved - they will be tried again at the end")
        if len(unsaved) == len(opened):
            self.empty_batches += 1
            if self.empty_batches >= 2:
                s7.log("!!! Two batches in a row produced no file - SingleFile auto-save looks OFF "
                       "(right-click the SingleFile button > Auto-save > all tabs). Stopping.")
                raise StopRun
            s7.log("   no file arrived for this batch - the browser will be restarted and these tabs tried again")
            return False
        self.empty_batches = 0
        return True

    # ---- outcomes ------------------------------------------------------------------------------------------
    def google_answered(self) -> None:
        bs = self.bs
        if bs["streak"] or bs["long_breaks"] or bs["blocked_since"] or bs.get("captcha_streak") or bs.get("quiet_until"):
            bs["streak"], bs["long_breaks"], bs["blocked_since"] = 0, 0, None
            bs["captcha_streak"], bs["quiet_until"] = 0, None
            save_block_state(bs)

    def control_has_results(self, item) -> bool:
        self._control_captcha = False
        if time.time() - getattr(self, "_control_ok_at", 0.0) < CONTROL_REUSE:
            s7.log("   'no results' - the control search answered a few minutes ago, so Google is answering")
            return True
        s7.log("   'no results' - checking with a search that always has results ...")
        self.open_tab(self.first_tab)
        self.first_tab = False
        from selenium.common.exceptions import TimeoutException
        try:
            self.driver.get(control_url(item.url))
        except TimeoutException:
            pass
        status, info = s7.Runner.wait_for_results(self, item)
        self.first_tab = self.drop_current_tab()
        if status == "quit":
            raise KeyboardInterrupt
        ok = status == "results"
        if not ok and not internet_ok():
            s7.log("   the control search did not load because the internet is down")
            self.wait_for_internet()
            return self.control_has_results(item)
        if ok:
            self._control_ok_at = time.time()
        self._control_captcha = _orig_classify(info or {}) == "captcha"
        s7.log("   the control search has results -> Google is answering" if ok
               else "   the control search is blocked too -> Google is blocking")
        return ok

    def captcha_quiet_seconds(self) -> float:
        return float(CAPTCHA_QUIET)

    def quiet_until_google_calms(self) -> None:
        """Leave Google alone until quiet_until. Edge is closed while this waits."""
        until = float(self.bs.get("quiet_until") or 0)
        left = until - time.time()
        if left <= 0:
            return
        self.rest_between_batches((min(left, CAPTCHA_QUIET), min(left, CAPTCHA_QUIET)),
                                  "after a CAPTCHA (2 min)")

    def on_block(self, item, why: str) -> None:
        """Save the open tabs, close Edge, rest, then quit; the watchdog starts the script again and it
        carries on from this query (finished pages are in run_state.json)."""
        log = s7.log
        bs = self.bs
        bs["streak"] += 1
        bs["blocked_since"] = bs["blocked_since"] or time.time()
        captcha = why == "captcha"
        if captcha:
            bs["captcha_streak"] = int(bs.get("captcha_streak") or 0) + 1
            bs["quiet_until"] = time.time() + self.captcha_quiet_seconds()
            bs["slow"] = True
        save_block_state(bs)
        self.state.set(item.key, "blocked")
        self.result[item.key] = "blocked"
        log(f"   Google block ({why}) - this query is dropped (not tried again). "
            "Saving the open tabs, then a new session carries on with the next query")
        self.save_open_batch("before quitting")
        give_up = OVERNIGHT_GIVE_UP_BLOCKED if OVERNIGHT else GIVE_UP_BLOCKED
        if time.time() - bs["blocked_since"] > give_up:
            log(f"!!! Google has been blocking for over {give_up // 3600} hours - stopping")
            BLOCK_FILE.unlink(missing_ok=True)
            raise StopRun
        self.close_browser()
        if captcha:
            left = max(0.0, float(bs["quiet_until"]) - time.time())
            self.rest_between_batches((left, left), "after a CAPTCHA (2 min)")
        elif bs["streak"] >= BLOCK_STREAK:
            streak = bs["streak"]
            bs["streak"] = 0
            save_block_state(bs)
            self.rest_between_batches(BLOCK_REST, f"- {streak} blocks in a row (2 min)")
        else:
            self.rest_between_batches(RESTART_REST, "before starting again")
        log(">>> quitting now - a new session starts with the next query")
        raise SystemExit(EXIT_RESTART)

    def retry_or_skip(self, item, status: str) -> None:
        if item.key not in self.retried:
            self.retried.add(item.key)
            s7.log("   this query will be tried once more")
            self.pending.insert(0, item)
            return
        self.result[item.key] = status
        self.blocked.add(item.card)
        s7.log(f"   skipped ({status}) - it will be tried again on the next run")

    def recover(self, item, exc: BaseException) -> None:
        """Unexpected problem (browser crashed / hung / anything else): restart the browser and carry on."""
        s7.log(f"   !!! problem: {type(exc).__name__}: {(str(exc).splitlines() or [''])[0][:200]}")
        for line in traceback.format_exc().splitlines()[-6:]:
            s7.log(f"      {line}")
        try:
            self.save_open_batch("before recovering")
        except StopRun:
            raise
        except Exception:  # noqa: BLE001
            for i in self.opened:
                if self.state.done.get(i.key) != "saved" and i.key not in self.save_retried:
                    self.save_retried.add(i.key)
                    self.pending.append(i)
            self.opened = []
        self.wait_for_internet()
        self.restart_browser()
        self.retry_or_skip(item, "error")

    # ---- one query -----------------------------------------------------------------------------------------
    def log_progress(self) -> None:
        """One terminal line that is easy to spot: >>> PROGRESS 14%"""
        total = len(getattr(self, "items", []) or [])
        done_states = ("saved", "n/a", "empty", "blocked")
        done = 0
        if total:
            done = sum(1 for item in self.items if self.state.done.get(item.key) in done_states)
        pct = 100 if total and done >= total else ((done * 100) // total if total else 0)
        s7.log(f">>> PROGRESS {pct}%   {done} of {total} pages done, {max(0, total - done)} left")

    def process(self, item) -> None:
        log = s7.log
        self.step += 1
        self.log_progress()
        tag = f"[{self.step}, {len(self.pending)} left]"
        if item.card in self.blocked:
            if self.state.done.get(item.key) is None and any(
                    self.state.done.get(i.key) == "blocked" for i in self.items if i.card == item.card):
                self.state.set(item.key, "blocked")
                log(f"{tag} {item.card} page {item.page}: dropped (page {item.page - 1} was blocked)")
            else:
                log(f"{tag} {item.card} page {item.page}: left for the next run (an earlier page was not loaded)")
            return
        open_it, reason = self.should_open_later_page(item)
        if not open_it:
            log(f"{tag} {item.card} page {item.page}: skipped ({reason})")
            self.state.set(item.key, "n/a")
            self.remember_page(item, {"posts": 0, "next": False})
            return
        log(f"{tag} {item.card} - page {item.page}")
        self.wait_for_internet()
        self.open_tab(self.first_tab)
        self.first_tab = False
        from selenium.common.exceptions import TimeoutException
        try:
            self.driver.get(item.url)
        except TimeoutException:
            pass
        status, info = self.wait_for_results(item)
        if status == "quit":
            raise KeyboardInterrupt

        if status == "results":
            self.google_answered()
            if item.page == 1:
                self.empty_streak = 0
            self.remember_page(item, info)
            self.opened.append(item)
            self.result[item.key] = "opened"
            log(f"   results page ready ({info.get('posts', 0)} LinkedIn links"
                f"{', has Next' if info.get('next') else ''}) - tab {len(self.opened)} of {self.batch_limit()} "
                f"in batch {self.batch_no}")
        elif status == "empty":
            self.google_answered()
            self.mark_empty(item)
            self.first_tab = self.drop_current_tab()
            self.note_empty(item)
        else:
            self.first_tab = self.drop_current_tab()
            if not internet_ok():
                log("   the internet is down or too slow - waiting, then trying this same query again")
                self.wait_for_internet()
                self.pending.insert(0, item)
                return
            if info and is_net_error(info):
                log("   the page did not load (network problem)")
                self.retry_or_skip(item, "network")
                return
            if _orig_classify(info or {}) == "soft_block" and self.control_has_results(item):
                self.google_answered()
                self.mark_empty(item, "soft block on this query - not tried again in this run")
                self.note_empty(item)
            else:
                kind = _orig_classify(info) if info else ""
                if getattr(self, "_control_captcha", False):
                    kind = "captcha"
                    self._control_captcha = False
                self.on_block(item, kind if kind in ("soft_block", "captcha") else status)
                return

        if self.empty_streak >= EMPTY_STREAK_WARN:
            self.empty_streak = 0
            self.slow_down(f"{EMPTY_STREAK_WARN} first pages in a row had no results")
            if self.opened:
                all_failed = not self.save_open_batch()
                self.close_batch_tabs()
                log(f"   batch {self.batch_no - 1} tabs closed")
                self.first_tab = True
                if all_failed:
                    self.restart_browser()
            if self.pending:
                span = OVERNIGHT_EMPTY_STREAK_REST if OVERNIGHT else EMPTY_STREAK_REST
                self.rest_between_batches(span, "- several first pages in a row had no results")
            return

        if len(self.opened) >= self.batch_limit():
            all_failed = not self.save_open_batch()
            self.close_batch_tabs()
            log(f"   batch {self.batch_no - 1} tabs closed")
            self.first_tab = True
            if all_failed:
                self.restart_browser()
            if self.pending:
                done = self.batch_no - 1
                if OVERNIGHT and done % OVERNIGHT_LONG_BREAK_EVERY == 0:
                    self.rest_between_batches(OVERNIGHT_LONG_BREAK, f"- a longer break after {done} batches")
                else:
                    gap = BATCH_GAP
                    if self.bs.get("slow"):
                        slow_gap = OVERNIGHT_SLOW_BATCH_GAP if OVERNIGHT else SLOW_BATCH_GAP
                        gap = (max(gap[0], slow_gap[0]), max(gap[1], slow_gap[1]))
                    self.rest_between_batches(gap)
            return
        if self.pending:
            self.pause_between_queries()

    def note_empty(self, item) -> None:
        """Count first pages in a row with no results. Later pages running out is normal."""
        if item.page == 1:
            self.empty_streak = getattr(self, "empty_streak", 0) + 1

    def mark_empty(self, item, why: str = "genuinely empty") -> None:
        self.state.set(item.key, "empty")
        self.result[item.key] = "empty"
        self.remember_page(item, {"posts": 0, "next": False})
        s7.log(f"   {why}" + ("" if item.page == 1 else f" (page {item.page})")
               + " - later pages for this query will be skipped")

    def run(self) -> None:
        global RUNNER
        RUNNER = self
        log = s7.log
        self.first_tab, self.opened, self.batch_no, self.step = True, [], 1, 0
        self.retried, self.save_retried = set(), set()
        self.errors, self.empty_batches, self.empty_streak = 0, 0, 0
        self._control_ok_at = 0.0
        self.bs = load_block_state(self.state.window_key)
        self.blocked = {i.card for i in self.items if self.state.done.get(i.key) == "blocked"}
        todo = [i for i in self.items if self.state.done.get(i.key) not in ("saved", "n/a", "empty", "blocked")]
        log(f"{len(todo)} page(s) to do, {len(self.items) - len(todo)} already done or dropped in an earlier "
            "session of this window")
        self.log_progress()
        if self.bs["streak"]:
            log(f"New session after a Google block ({self.bs['streak']} block(s) in a row so far)")
        if self.bs.get("slow"):
            log(f"Slower pace: Google pushed back earlier in this window. "
                f"Tabs are saved in batches of {self.batch_limit()}.")
        else:
            log(f"Tabs are saved in batches of {BATCH_TABS}.")
        if todo:
            self.close_old_tabs()
            self.quiet_until_google_calms()
        self.pending = list(todo)
        while True:
            while self.pending:
                item = self.pending.pop(0)
                try:
                    self.process(item)
                    self.errors = 0
                except KeyboardInterrupt:
                    raise
                except Exception as exc:  # noqa: BLE001 - browser crash, hang, anything: recover and go on
                    self.errors += 1
                    if self.errors >= MAX_ERRORS_IN_A_ROW:
                        log(f"!!! {self.errors} problems in a row - stopping")
                        raise StopRun(restartable=True) from exc
                    try:
                        self.recover(item, exc)
                    except KeyboardInterrupt:
                        raise
                    except Exception as exc2:  # noqa: BLE001
                        log(f"   !!! recovery failed: {type(exc2).__name__}: {(str(exc2).splitlines() or [''])[0][:200]}")
                        self.errors += 1
                        if self.errors >= MAX_ERRORS_IN_A_ROW:
                            raise StopRun(restartable=True) from exc2
                        time.sleep(60)
            try:
                self.save_open_batch("last")
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001
                log(f"   !!! could not finish the last batch: {type(exc).__name__}")
            if not self.pending:
                break
        time.sleep(3)
        self.scan()
        self.log_progress()
        BLOCK_FILE.unlink(missing_ok=True)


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
    global OVERNIGHT, BATCH_TABS, BATCH_GAP, RESTART_REST
    if "--overnight" in sys.argv:
        sys.argv.remove("--overnight")
        OVERNIGHT = True
        s7.alert_beep = lambda *a, **k: None
        s7.RESULT_TIMEOUT = OVERNIGHT_WAIT
        s7.BATCH_SAVE_WAIT = OVERNIGHT_WAIT
        s7.input = auto_answer
        if not BATCH_SET:
            BATCH_TABS = OVERNIGHT_BATCH_TABS
        BATCH_GAP, RESTART_REST = OVERNIGHT_BATCH_GAP, OVERNIGHT_RESTART_REST
        s7.DELAY_MIN, s7.DELAY_MAX = OVERNIGHT_QUERY_GAP
        s7.SOFT_BLOCK_COOLDOWN = OVERNIGHT_SOFT_BLOCK_COOLDOWN
        s7.log(f"OVERNIGHT mode: no beeps except {CAPTCHA_BEEPS} for a CAPTCHA (skipped after "
               f"{CAPTCHA_WAIT // 60} min), SingleFile auto-save must be ON, the end question is answered by itself.")
        batch_mins = (f"{BATCH_GAP[0] // 60} min" if BATCH_GAP[0] == BATCH_GAP[1]
                      else f"{BATCH_GAP[0] // 60}-{BATCH_GAP[1] // 60} min")
        break_mins = (f"{OVERNIGHT_LONG_BREAK[0] // 60} min" if OVERNIGHT_LONG_BREAK[0] == OVERNIGHT_LONG_BREAK[1]
                      else f"{OVERNIGHT_LONG_BREAK[0] // 60}-{OVERNIGHT_LONG_BREAK[1] // 60} min")
        s7.log(f"Overnight pacing: {OVERNIGHT_QUERY_GAP[0]}-{OVERNIGHT_QUERY_GAP[1]} s between queries, "
               f"{BATCH_TABS} tabs per batch, {batch_mins} between batches, "
               f"{break_mins} break after every {OVERNIGHT_LONG_BREAK_EVERY} batches.")


def take_today_arg() -> None:
    """--today=YYYY-MM-DD: search as if it were that day (the watchdog pins the start date, so a
    restart after midnight resumes the same days instead of starting a new window)."""
    for a in list(sys.argv[1:]):
        if a.startswith("--today="):
            sys.argv.remove(a)
            fixed = date.fromisoformat(a.split("=", 1)[1])

            class FixedDate(date):
                @classmethod
                def today(cls):
                    return fixed

            s7.date = FixedDate


def take_batch_arg() -> None:
    global BATCH_TABS, BATCH_SET
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--batch" and i + 1 < len(args):
            BATCH_TABS, BATCH_SET = max(1, int(args[i + 1])), True
            del sys.argv[i + 1:i + 3]
            return
        if a.startswith("--batch="):
            BATCH_TABS, BATCH_SET = max(1, int(a.split("=", 1)[1])), True
            del sys.argv[i + 1]
            return


s7.build_plan = build_plan
s7.Runner = BatchedRunner

def run_main() -> int:
    take_today_arg()
    take_batch_arg()
    take_overnight_arg()
    keep_pc_awake()
    try:
        if not {"--dry-run", "--setup", "--mark-covered"} & set(sys.argv):
            wait_for_other_runs()
        code = s7.main()
    except KeyboardInterrupt:
        return 1
    except SystemExit as exc:
        if isinstance(exc.code, int) or exc.code is None:
            return exc.code or 0
        s7.log(f"!!! {exc.code}")
        return EXIT_CRASH
    except Exception:  # noqa: BLE001
        s7.log("!!! Script 10 crashed:")
        for line in traceback.format_exc().splitlines():
            s7.log(f"      {line}")
        return EXIT_CRASH
    if STOP_RESTARTABLE is not None:
        return EXIT_CRASH if STOP_RESTARTABLE else EXIT_STOPPED
    return code


if __name__ == "__main__":
    sys.exit(run_main())
