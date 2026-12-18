"""
Script 7 - Run the Google job-role searches in Microsoft Edge and save the result pages with SingleFile.

What it does (nothing in scripts 01-06 is modified; script 01 is only imported to build the same queries):
  1. Works out the days still to search (same 5-day rule as Script 1, no overlap).
  2. Builds the queries for the JOB-ROLE cards (+ the Tamer Omar profile card). Other profile cards are skipped,
     and so are the cards in SKIP_CARDS (see the settings below) unless you pass --include-skipped.
  3. Opens each query in its own tab of ONE Edge window (a dedicated profile that stays open between runs),
     pages 1–3. Later pages are skipped when the previous page had no Next link / few results (or was empty).
     It waits for the page: if Google shows the "I'm not a robot" box, you tick it and the run carries on.
     The browser is never closed, so the box normally appears once per session.
  4. When every query tab is open, it beeps: right-click the SingleFile button > "Save all tabs" (one click).
     (Or --save-mode auto: SingleFile's auto-save saves each page as it loads.)
     Each file is checked (right search, real results) and moved into the project root as
     "LinkedIn-Post (...).html", ready for Scripts 2 and 3. Other tabs that get saved are simply set aside.
  5. When every page is done, the days are recorded as covered (same tables Script 1 uses).

One-time setup:  RUN_07A_Setup_Browser.bat      Daily:  RUN_07B_Run_Daily_Searches.bat
Keys while it waits:  S = skip this query   R = reload the tab   Q / Ctrl+C = stop (asks to mark days covered; default Yes)
                      E = accept a soft-block / yeti page as genuinely empty (during soft-block retries)
                      D = stop waiting for "Save all tabs" (what has arrived is kept)
Soft block: auto-reloads a few times, then skips to the next query (retried on a later run).
  If you closed the window without answering:  python run_search_and_save.py --mark-covered
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    import msvcrt          # Windows keyboard polling (S / R / Q keys)
except ImportError:        # pragma: no cover
    msvcrt = None

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
S1_PATH = ROOT / "01_Generate_Search_Date_Range" / "generate_search_date_range.py"

PROFILE_DIR = Path(os.environ.get("LINKEDIN_07_PROFILE") or HERE / "edge_profile")
DEBUG_PORT = int(os.environ.get("LINKEDIN_07_PORT") or 9333)
STAGING = HERE / "downloads"          # SingleFile saves here (Edge's download folder for this profile)
REJECTED = HERE / "rejected"          # pages that were not wanted (wrong search, CAPTCHA, empty, duplicate)
LOG_DIR = HERE / "logs"
STATE_FILE = HERE / "run_state.json"
SETUP_MARKER = PROFILE_DIR / ".setup_done"

# ---- settings you may change -------------------------------------------------------------------------
PAGES_PER_CARD = 3                                  # pages 1–3; later pages skipped when the previous one is short
INCLUDE_PROFILE_CARDS = ("Profile: Tamer Omar",)    # the only profile card that is automated
SKIP_CARDS = ("Digital Transformation Director", "SaaS Director / SaaS Operations",   # your red cards: never run
              "Delivery Director / Delivery Manager", "CTO / Technology Director",
              "Engineering Director / VP Engineering", "Product Director / Product Management")
# --test (RUN_07T) runs only these cards and does NOT record the days as covered
TEST_CARDS = ("Program Director / Program Manager", "Project Director / Project Manager",
              "Delivery Director / Delivery Manager", "Profile: Tamer Omar")
MIN_PAGES_TO_JUDGE = 5      # any OTHER card Script 1 rates red is skipped only once 5+ saved pages back that up
DELAY_MIN, DELAY_MAX = 8, 20                        # seconds between queries (random, to look human)
SOFT_BLOCK_COOLDOWN = (15, 25)                      # pause after a soft block before the next query
RESULT_TIMEOUT = 600                                # seconds to wait for a results page (CAPTCHA etc.)
SOFT_BLOCK_AUTO_RELOADS = 1                         # one short reload, then move on to the next query
SOFT_BLOCK_RELOAD_WAIT = 5                          # seconds to wait before that one reload
SAVE_WAIT = 30                                      # seconds to wait for SingleFile before asking you to click it
SAVE_MANUAL_WAIT = 180                              # seconds to wait for your manual SingleFile click
BATCH_SAVE_WAIT = 900                               # seconds to wait for "Save all tabs" to deliver every file
# Open page N+1 only if page N had a Next link, or at least this many LinkedIn post links
MIN_RESULTS_FOR_NEXT_PAGE = 8
KEEP_REJECTED_DAYS = 14
# -------------------------------------------------------------------------------------------------------

EDGE_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]
SINGLEFILE_EDGE_URL = "https://microsoftedge.microsoft.com/addons/detail/efnbkdcfmcmnhlkaijjjmhjjgladedno"


class BrowserGone(Exception):
    """The Edge window / tab was closed while the script was working."""


# =====================================================================================
# logging / keyboard
# =====================================================================================
def log(msg: str) -> None:
    line = f"{datetime.now():%H:%M:%S}  {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:   # console that cannot show the full-width colon in file names
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(line.encode(enc, errors="replace").decode(enc, errors="replace"), flush=True)
    try:
        LOG_DIR.mkdir(exist_ok=True)
        with (LOG_DIR / f"run_{date.today().isoformat()}.log").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


# Physical key state (works even when Edge has focus). msvcrt alone only sees keys
# typed into the console window — which is why S / E looked "dead" during soft block.
_KEY_VK = {"s": 0x53, "e": 0x45, "q": 0x51, "r": 0x52, "d": 0x44}
_keys_held: set[int] = set()


def poll_key() -> str:
    """Return a one-shot control key: s / e / q / r / d, or ''."""
    if msvcrt and msvcrt.kbhit():
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):          # arrow / function key prefix — discard
            if msvcrt.kbhit():
                msvcrt.getwch()
            return ""
        ch = ch.lower()
        return ch if ch in _KEY_VK else ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        # Ignore while Ctrl / Alt / Win held (browser or system shortcuts)
        if (user32.GetAsyncKeyState(0x11) & 0x8000) or (user32.GetAsyncKeyState(0x12) & 0x8000) or (
            user32.GetAsyncKeyState(0x5B) & 0x8000
        ) or (user32.GetAsyncKeyState(0x5C) & 0x8000):
            _keys_held.clear()
            return ""
        pressed = ""
        for ch, vk in _KEY_VK.items():
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            was = vk in _keys_held
            if down and not was and not pressed:
                pressed = ch
            if down:
                _keys_held.add(vk)
            else:
                _keys_held.discard(vk)
        return pressed
    except Exception:
        return ""


def alert_beep(times: int = 1, gap: float = 0.35) -> None:
    """Audible alert when your attention is needed (soft block, CAPTCHA, Save all tabs, etc.)."""
    for i in range(max(1, times)):
        try:
            import winsound
            # Short system beep — more reliable on Windows than a lone \\a
            winsound.Beep(1200, 220)
        except Exception:
            print("\a", end="", flush=True)
        if i + 1 < times:
            time.sleep(gap)


# =====================================================================================
# importing Script 1 (read-only) to build exactly the same queries
# =====================================================================================
def load_script1():
    if not S1_PATH.exists():
        raise SystemExit(f"Script 1 not found at {S1_PATH}. Folder 07 must sit beside 01_Generate_Search_Date_Range.")
    sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location("script1_queries", S1_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# =====================================================================================
# plan
# =====================================================================================
def make_match_key(url: str) -> tuple[str, int]:
    """(search text, result offset) - identifies which query a saved page belongs to."""
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    q = " ".join((qs.get("q", [""])[0]).split())
    try:
        start = int(qs.get("start", ["0"])[0])
    except ValueError:
        start = 0
    return q, start


@dataclass
class Item:
    card: str
    page: int
    url: str

    @property
    def key(self) -> str:
        return f"{self.card}|{self.page}"

    @property
    def match(self) -> tuple[str, int]:
        return make_match_key(self.url)


def build_plan(s1, conn, after: date, before_excl: date, pages: int, include_red: bool, only: str,
               only_cards: tuple[str, ...] = ()) -> tuple[list[Item], list[str]]:
    perf = s1.card_performance(conn)
    after_s, before_s = after.isoformat(), before_excl.isoformat()
    items: list[Item] = []
    notes: list[str] = []
    wanted_profiles = [p for p in INCLUDE_PROFILE_CARDS if p in s1.PROFILE_CARDS]
    for p in INCLUDE_PROFILE_CARDS:
        if p not in s1.PROFILE_CARDS:
            notes.append(f"{p}: not in profile_cards.csv (or Active = no) - skipped")
    for name, _desc in s1.ROLES:
        is_profile = name in s1.PROFILE_CARDS
        if is_profile and name not in wanted_profiles:
            continue
        if only and only.lower() not in name.lower():
            continue
        if only_cards and name not in only_cards:
            continue
        if not include_red and not is_profile:
            if name in SKIP_CARDS:
                notes.append(f"{name}: in SKIP_CARDS - skipped (use --include-skipped to run it)")
                continue
            level, badge, _ = s1.rate_card(perf.get(name), is_profile)
            pages_saved = (perf.get(name) or {}).get("files", 0)
            if level == "red" and pages_saved >= MIN_PAGES_TO_JUDGE:
                notes.append(f"{name}: rated RED on {pages_saved} saved pages ({badge}) - skipped")
                continue
        base = s1.build_search_url(name, after_s, before_s)
        for page in range(1, pages + 1):
            url = base if page == 1 else f"{base}&start={(page - 1) * 10}"
            items.append(Item(name, page, url))
    return items, notes


# =====================================================================================
# run state (so an interrupted run resumes instead of repeating pages)
# =====================================================================================
class State:
    def __init__(self, window_key: str, fresh: bool = False) -> None:
        self.window_key = window_key
        self.done: dict[str, str] = {}
        if STATE_FILE.exists() and not fresh:
            try:
                data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                if data.get("window") == window_key:
                    self.done = dict(data.get("done", {}))
            except (OSError, ValueError):
                pass

    def set(self, key: str, value: str) -> None:
        self.done[key] = value
        STATE_FILE.write_text(json.dumps({"window": self.window_key, "done": self.done}, indent=1), encoding="utf-8")

    def clear(self) -> None:
        STATE_FILE.unlink(missing_ok=True)


# =====================================================================================
# saved-file handling (staging folder -> project root)
# =====================================================================================
RESULT_LINK_RE = re.compile(r"href=[\"']?https://[a-z.]*linkedin\.com/posts/", re.I)


def read_header_url(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(3000)
    except OSError:
        return ""
    m = re.search(r"\burl:\s*(\S+)", head)
    return m.group(1) if m else ""


def count_result_links(path: Path) -> int:
    try:
        return len(RESULT_LINK_RE.findall(path.read_text(encoding="utf-8", errors="ignore")))
    except OSError:
        return 0


def project_file_name(now: datetime | None = None) -> str:
    """Same naming as your SingleFile exports: LinkedIn-Post (2026-12-03 8：07：33 pm).html"""
    t = now or datetime.now()
    hour = t.strftime("%I").lstrip("0") or "12"
    return f"LinkedIn-Post ({t:%Y-%m-%d} {hour}：{t:%M}：{t:%S} {t.strftime('%p').lower()}).html"


def unique_target(folder: Path) -> Path:
    t = datetime.now()
    for _ in range(120):
        target = folder / project_file_name(t)
        if not target.exists():
            return target
        t += timedelta(seconds=1)
    return folder / f"LinkedIn-Post ({datetime.now():%Y%m%d-%H%M%S%f}).html"


def reject(path: Path, reason: str) -> None:
    dest_dir = REJECTED / reason
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    if dest.exists():
        dest = dest_dir / f"{path.stem}__{datetime.now():%H%M%S}{path.suffix}"
    shutil.move(str(path), str(dest))


def scan_staging(staging: Path, by_match: dict, state: State, dest_root: Path, quiet: bool = False) -> list[str]:
    """Look at every new file SingleFile saved. A file belonging to a planned query with real results goes to the
    project root; anything else goes to rejected\\. Returns the item keys saved in this pass."""
    saved: list[str] = []
    if not staging.is_dir():
        return saved
    for f in sorted(staging.glob("*.html")):
        try:
            if time.time() - f.stat().st_mtime < 2 or f.stat().st_size < 1000:
                continue                      # still being written
        except OSError:
            continue
        url = read_header_url(f)
        if not url:
            reject(f, "no_header"); continue
        item = by_match.get(make_match_key(url))
        if item is None:
            reject(f, "other_page"); continue
        if state.done.get(item.key) == "saved":
            reject(f, "duplicate"); continue
        if count_result_links(f) == 0:
            # Often Google's soft-block yeti page ("did not match any documents"), not a real empty search.
            # Do not mark empty — leave the query unfinished so the next run retries it.
            reject(f, "no_results")
            if not quiet:
                log(f"   {item.card}, page {item.page}: saved page had no LinkedIn results "
                    "(often a Google soft block) - left unfinished for retry")
            continue
        target = unique_target(dest_root)
        shutil.move(str(f), str(target))
        state.set(item.key, "saved")
        saved.append(item.key)
        if not quiet:
            log(f"   saved -> {target.name}   ({item.card}, page {item.page})")
    return saved


def clean_old_rejected() -> None:
    if not REJECTED.is_dir():
        return
    cutoff = time.time() - KEEP_REJECTED_DAYS * 86400
    for f in REJECTED.rglob("*.html"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass


# =====================================================================================
# browser
# =====================================================================================
def find_edge() -> Path:
    for p in EDGE_CANDIDATES:
        if p.exists():
            return p
    raise SystemExit("Microsoft Edge not found. Edit EDGE_CANDIDATES in run_search_and_save.py.")


def cdp_up() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=2):
            return True
    except Exception:  # noqa: BLE001
        return False


def write_download_prefs() -> None:
    """Make this profile download into downloads\\ with no prompt. Only possible while Edge is not running."""
    prefs = PROFILE_DIR / "Default" / "Preferences"
    prefs.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if prefs.exists():
        try:
            data = json.loads(prefs.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return                           # do not touch a file we cannot read
    STAGING.mkdir(exist_ok=True)
    dl = data.setdefault("download", {})
    dl["default_directory"] = str(STAGING)
    dl["prompt_for_download"] = False
    dl["directory_upgrade"] = True
    data.setdefault("savefile", {})["default_directory"] = str(STAGING)
    prefs.write_text(json.dumps(data), encoding="utf-8")


def start_edge(urls: tuple[str, ...] = ()) -> None:
    if not cdp_up():
        write_download_prefs()
        cmd = [str(find_edge()), f"--remote-debugging-port={DEBUG_PORT}", f"--user-data-dir={PROFILE_DIR}",
               "--no-first-run", "--no-default-browser-check", *urls]
        subprocess.Popen(cmd)
        for _ in range(40):
            if cdp_up():
                break
            time.sleep(0.5)
        else:
            raise SystemExit("Edge did not start with the remote-debugging port. Close every Edge window that uses "
                             f"the profile {PROFILE_DIR} and try again.")
    elif urls:
        subprocess.Popen([str(find_edge()), f"--user-data-dir={PROFILE_DIR}", *urls])


def attach():
    try:
        from selenium import webdriver
        from selenium.webdriver.edge.options import Options
    except ImportError:
        raise SystemExit("selenium is not installed. Run:  python -m pip install selenium")
    opts = Options()
    opts.debugger_address = f"127.0.0.1:{DEBUG_PORT}"
    driver = webdriver.Edge(options=opts)
    driver.set_page_load_timeout(60)
    return driver


PAGE_JS = """
const t = document.body ? document.body.innerText.slice(0, 4000) : '';
// Only real result links: the link itself must point to linkedin.com/posts/. Google's own links (Images, Videos,
// "try fewer keywords"...) also contain the search text "site:linkedin.com/posts/" but point to google.com.
let posts = 0;
for (const a of document.querySelectorAll('a[href]')) {
  try { const u = new URL(a.href, location.href);
        if (/(^|\\.)linkedin\\.com$/i.test(u.hostname) && u.pathname.startsWith('/posts/')) posts++; } catch (e) {}
}
return {url: location.href, ready: document.readyState, text: t,
        posts: posts,
        next: !!document.querySelector('#pnnext, a[aria-label="Next page"], a[aria-label="Next"]'),
        recaptcha: !!document.querySelector('iframe[src*="recaptcha"], #recaptcha, form#captcha-form')};
"""


def page_info(driver) -> dict:
    from selenium.common.exceptions import NoSuchWindowException, WebDriverException
    try:
        return driver.execute_script(PAGE_JS) or {}
    except NoSuchWindowException:
        raise BrowserGone()
    except WebDriverException as exc:
        text = str(exc).lower()
        if "no such window" in text or "disconnected" in text or "target window already closed" in text:
            raise BrowserGone()
        return {}


def classify(info: dict) -> str:
    url, text = (info.get("url") or "").lower(), (info.get("text") or "").lower()
    if "consent." in url:
        return "consent"
    if "/sorry/" in url or info.get("recaptcha") or "unusual traffic" in text or "not a robot" in text:
        return "captcha"
    # Google often shows the yeti / "did not match any documents" page when it is rate-limiting,
    # not when the query is truly empty. Treat that as a soft block and wait / retry.
    if "did not match any documents" in text or "no results found for" in text:
        return "soft_block"
    if info.get("posts", 0) > 0:
        return "results"
    if info.get("ready") != "complete":
        return "loading"
    return "unknown"


# =====================================================================================
# the run
# =====================================================================================
class Runner:
    def __init__(self, driver, items: list[Item], state: State, dest_root: Path, delay: tuple[float, float],
                 save_mode: str = "batch") -> None:
        self.driver, self.items, self.state, self.dest_root, self.delay = driver, items, state, dest_root, delay
        self.save_mode = save_mode
        self.by_match = {i.match: i for i in items}
        self.result: dict[str, str] = {}
        # card -> page number -> {posts, next, ...} from the live tab (used to skip page 2/3 when short)
        self.page_info_by_card: dict[str, dict[int, dict]] = {}
        self.saw_soft_block = False

    def close_old_tabs(self) -> None:
        """Close tabs left from earlier runs so "Save all tabs" saves only today's queries.
        One tab is kept, so the browser window (and Google's 'not a robot' approval) stays alive."""
        d = self.driver
        handles = list(d.window_handles)
        if len(handles) <= 1:
            return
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
        log(f"Closed {len(handles) - 1} tab(s) from an earlier run (the browser stays open).")

    def wait_for_batch(self, opened: list[Item]) -> None:
        """All query tabs are open: you click SingleFile > Save all tabs once; files are picked up as they arrive."""
        def pending() -> list[Item]:
            return [i for i in opened if self.state.done.get(i.key) not in ("saved", "empty")]
        self.scan()
        left = pending()
        if not left:
            return
        alert_beep(5)
        log(f">>> All {len(opened)} query tab(s) are open. Right-click the SingleFile button > 'Save all tabs'.")
        log("    I will pick up the files by myself.   [D] stop waiting   [Q] quit")
        deadline, last = time.time() + BATCH_SAVE_WAIT, 0.0
        while left and time.time() < deadline:
            self.scan()
            left = pending()
            key = poll_key()
            if key == "q":
                raise KeyboardInterrupt
            if key == "d":
                break
            if time.time() - last > 20:
                last = time.time()
                names = ", ".join(f"{i.card} p{i.page}" for i in left[:3]) + (" ..." if len(left) > 3 else "")
                log(f"   saved {len(opened) - len(left)} of {len(opened)} - still waiting for: {names}   [D] stop waiting")
            time.sleep(1)
        for i in opened:
            self.result[i.key] = self.state.done.get(i.key) if self.state.done.get(i.key) in ("saved", "empty") else "not saved"
        if left:
            log(f"   {len(left)} page(s) not saved - they will be opened again on the next run")

    def scan(self) -> list[str]:
        return scan_staging(STAGING, self.by_match, self.state, self.dest_root)

    def open_tab(self, first: bool) -> None:
        d = self.driver
        if first and (d.current_url.startswith(("about:", "edge://", "data:"))):
            return
        d.switch_to.new_window("tab")

    def _pause_interruptible(self, seconds: float, *, allow_empty: bool = False) -> str | None:
        """Sleep while still scanning staging and accepting S/R/Q/(E). Returns the key, or None."""
        end = time.time() + max(0.0, seconds)
        while time.time() < end:
            self.scan()
            key = poll_key()
            if key in ("s", "q", "r") or (allow_empty and key == "e"):
                return key
            time.sleep(0.5)
        return None

    def wait_for_results(self, item: Item) -> tuple[str, dict]:
        start, last_note = time.time(), 0.0
        soft_reloads = 0
        shown: str | None = None
        while True:
            self.scan()
            info = page_info(self.driver)
            kind = classify(info)
            if kind == "results":
                return "results", info
            if kind == "soft_block":
                self.saw_soft_block = True
                if soft_reloads < SOFT_BLOCK_AUTO_RELOADS:
                    soft_reloads += 1
                    log(f"   Google soft block (yeti / 'no documents') - one quick reload "
                        f"in {SOFT_BLOCK_RELOAD_WAIT}s, then move on if still blocked")
                    key = self._pause_interruptible(SOFT_BLOCK_RELOAD_WAIT, allow_empty=True)
                    if key == "s":
                        return "skip", info
                    if key == "e":
                        return "empty", info
                    if key == "q":
                        return "quit", info
                    self.driver.refresh()
                    key = self._pause_interruptible(3, allow_empty=True)
                    if key == "s":
                        return "skip", info
                    if key == "e":
                        return "empty", info
                    if key == "q":
                        return "quit", info
                    continue
                # Still blocked: leave unfinished and go to the next query (retried later)
                log("   soft block still there - moving on to the next query (will retry later)")
                return "skip", info
            elif kind in ("captcha", "consent") and shown != kind:
                shown = kind
                alert_beep(5)
                what = "tick the 'I'm not a robot' box" if kind == "captcha" else "accept / dismiss the Google consent page"
                log(f"   >>> Please {what} in the browser. I will carry on by myself.   [S] skip   [Q] quit")
            elif kind == "unknown" and time.time() - start > 60 and shown != "unknown":
                shown = "unknown"
                alert_beep(3)
                log("   >>> This tab is not a results page. Fix it in the browser if you can.   [S] skip   [R] reload   [Q] quit")
            key = poll_key()
            if key == "s":
                return "skip", info
            if key == "q":
                return "quit", info
            if key == "r":
                self.driver.refresh()
                shown = None
            if time.time() - start > RESULT_TIMEOUT:
                return "timeout", info
            if time.time() - last_note > 30 and kind in ("captcha", "consent", "unknown", "loading"):
                last_note = time.time()
                log(f"   waiting ({kind})... {int(time.time() - start)}s")
            time.sleep(1)

    def wait_for_save(self, item: Item) -> bool:
        deadline = time.time() + SAVE_WAIT
        while time.time() < deadline:
            if item.key in self.scan() or self.state.done.get(item.key) == "saved":
                return True
            time.sleep(1)
        log("   >>> SingleFile has not saved this page yet. Click the SingleFile button on this tab "
            "(or switch on its auto-save: right-click the button > Auto-save > all tabs).   [S] skip   [Q] quit")
        alert_beep(5)
        deadline = time.time() + SAVE_MANUAL_WAIT
        while time.time() < deadline:
            if item.key in self.scan() or self.state.done.get(item.key) == "saved":
                return True
            key = poll_key()
            if key in ("s", "q"):
                if key == "q":
                    raise KeyboardInterrupt
                return False
            time.sleep(1)
        return False

    def remember_page(self, item: Item, info: dict) -> None:
        self.page_info_by_card.setdefault(item.card, {})[item.page] = info

    def should_open_later_page(self, item: Item) -> tuple[bool, str]:
        """Page 2/3 only when the previous page looked like it had more results.
        Returns (open?, reason_if_skipped). Missing previous-page live info still opens
        (resume case); empty / n/a / short previous pages are skipped."""
        if item.page <= 1:
            return True, ""
        prev_page = item.page - 1
        prev_info = (self.page_info_by_card.get(item.card) or {}).get(prev_page)
        if prev_info is None:
            prev_status = self.state.done.get(f"{item.card}|{prev_page}")
            if prev_status in ("empty", "n/a"):
                return False, f"page {prev_page} was {prev_status}"
            # Previous page was saved in an earlier run (or not seen yet): try this page;
            # Google's empty response will stop further pages.
            return True, ""
        if prev_info.get("next") or prev_info.get("posts", 0) >= MIN_RESULTS_FOR_NEXT_PAGE:
            return True, ""
        posts = prev_info.get("posts", 0)
        return False, f"page {prev_page} was short ({posts} LinkedIn links, no Next)"

    def run(self) -> None:
        first_tab = True
        opened: list[Item] = []
        # soft-block / skip / timeout stay unfinished and are retried; only saved / empty / n/a are done
        todo = [i for i in self.items if self.state.done.get(i.key) not in ("saved", "n/a", "empty")]
        log(f"{len(todo)} page(s) to do, {len(self.items) - len(todo)} already done in an earlier run of this window")
        if todo:
            self.close_old_tabs()
        for n, item in enumerate(todo, 1):
            open_it, reason = self.should_open_later_page(item)
            if not open_it:
                log(f"[{n}/{len(todo)}] {item.card} page {item.page}: skipped ({reason})")
                self.state.set(item.key, "n/a")
                # Mark as short so page 3 is also skipped when page 2 was n/a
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
            if status == "results":
                self.remember_page(item, info)
                if self.save_mode == "batch":
                    opened.append(item)
                    self.result[item.key] = "opened"
                    log(f"   results page ready ({info.get('posts', 0)} LinkedIn links"
                        f"{', has Next' if info.get('next') else ''}) - left open for 'Save all tabs'")
                elif self.wait_for_save(item):
                    self.result[item.key] = "saved"
                else:
                    self.result[item.key] = "not saved"
                    log("   not saved - it will be tried again on the next run")
            elif status == "empty":
                self.state.set(item.key, "empty")
                self.result[item.key] = "empty"
                self.remember_page(item, {"posts": 0, "next": False})
                log("   Accepted as genuinely empty"
                    + ("" if item.page == 1 else f" (page {item.page})")
                    + " - later pages for this card will be skipped")
            else:
                self.result[item.key] = status
                log(f"   skipped ({status}) - it will be tried again on the next run")
                if status == "skip" and len(self.driver.window_handles) > 1:
                    try:
                        self.driver.close()
                        self.driver.switch_to.window(self.driver.window_handles[-1])
                    except Exception:  # noqa: BLE001
                        pass
            if n < len(todo):
                lo, hi = SOFT_BLOCK_COOLDOWN if self.saw_soft_block else self.delay
                pause = random.uniform(lo, hi)
                why = " (cooldown after soft block)" if self.saw_soft_block else ""
                log(f"   pause {pause:.0f}s{why}")
                end = time.time() + pause
                while time.time() < end:
                    self.scan()
                    if poll_key() == "q":
                        raise KeyboardInterrupt
                    time.sleep(1)
        if opened:
            self.wait_for_batch(opened)
        time.sleep(3)
        self.scan()                            # a last look for a late save


# =====================================================================================
# setup (one time)
# =====================================================================================
SETUP_TEXT = f"""
=== ONE-TIME SETUP of the automation browser ===
An Edge window with its own profile has opened (profile folder: {PROFILE_DIR}).
In THAT window:
  1. Sign in at google.com (optional, but Google then asks "I'm not a robot" less often).
  2. Install SingleFile from the Edge Add-ons tab that opened, then pin its button to the toolbar.
  3. Daily runs: when all query tabs are open you right-click the SingleFile button > "Save all tabs" (one click).
     Auto-save is NOT needed. (Only if you prefer --save-mode auto: right-click > Auto-save > all tabs.)
  4. Edge > Settings > Downloads: the location should be  {STAGING}
     and "Ask me what to do with each download" should be OFF. (The script set this for you.)
The file name template in SingleFile does not matter: the script renames the files itself.
"""


def setup_mode() -> int:
    start_edge((SINGLEFILE_EDGE_URL, "https://www.google.com"))
    print(SETUP_TEXT)
    input("Press Enter here when SingleFile is installed... ")
    log("Self-test: opening example.com - click the SingleFile button on that tab (not needed if auto-save is on).")
    STAGING.mkdir(exist_ok=True)
    before = {p.name for p in STAGING.glob("*.html")}
    driver = attach()
    driver.switch_to.new_window("tab")
    try:
        driver.get("https://example.com")
    except Exception:  # noqa: BLE001
        pass
    found = None
    downloads = Path(os.environ.get("USERPROFILE", "")) / "Downloads"
    dl_before = {p.name for p in downloads.glob("*.html")} if downloads.is_dir() else set()
    for _ in range(120):
        new = [p for p in STAGING.glob("*.html") if p.name not in before]
        if new:
            found = new[0]
            break
        time.sleep(1)
    if found:
        log(f"OK - SingleFile saved {found.name} into downloads\\. Setup is complete.")
        reject(found, "other_page")
        SETUP_MARKER.write_text(f"{datetime.now():%Y-%m-%d %H:%M}", encoding="utf-8")
        return 0
    stray = [p for p in downloads.glob("*.html") if p.name not in dl_before] if downloads.is_dir() else []
    if stray:
        log(f"SingleFile saved to your normal Downloads folder instead ({stray[0].name}). In Edge: Settings > Downloads > "
            f"Location, choose {STAGING}, then run this setup again.")
    else:
        log("No file appeared within 2 minutes. Check that SingleFile is installed and that you clicked its button on the "
            "example.com tab, then run this setup again.")
    if input("Continue anyway and mark setup as done? (y/N) ").strip().lower() == "y":
        SETUP_MARKER.write_text("manual", encoding="utf-8")
        return 0
    return 1


# =====================================================================================
# main
# =====================================================================================
def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="Run the Google job-role searches in Edge and save the pages with SingleFile.")
    ap.add_argument("--setup", action="store_true", help="One-time browser setup (sign in, install SingleFile, auto-save).")
    ap.add_argument("--dry-run", action="store_true", help="Show the plan only; open nothing.")
    ap.add_argument("--only", default="", help="Only cards whose name contains this text (for testing).")
    ap.add_argument("--pages", type=int, default=PAGES_PER_CARD, help="Result pages per card (default 3).")
    ap.add_argument("--include-skipped", "--include-red", dest="include_red", action="store_true",
                    help="Also run the cards that are normally skipped (SKIP_CARDS and well-evidenced red cards).")
    ap.add_argument("--no-record", action="store_true", help="Do not record the days as covered in the database.")
    ap.add_argument("--test", action="store_true",
                    help="Test run: only the TEST_CARDS (3 job roles + Tamer Omar); days are not recorded as covered.")
    ap.add_argument("--force", action="store_true", help="Ignore coverage and use the full 5-day window (testing; never records).")
    ap.add_argument("--reset", action="store_true", help="Forget progress of an interrupted run.")
    ap.add_argument("--mark-covered", action="store_true",
                    help="Mark today's uncovered search days as covered (no browser). Use after stopping early "
                         "so the next run does not search the same days again.")
    ap.add_argument("--save-mode", choices=("batch", "auto"), default="batch",
                    help="batch (default): open all tabs, then you click SingleFile > Save all tabs once. "
                         "auto: SingleFile auto-save saves each tab as it loads.")
    ap.add_argument("--delay-min", type=float, default=DELAY_MIN)
    ap.add_argument("--delay-max", type=float, default=DELAY_MAX)
    args = ap.parse_args()

    if args.setup:
        return setup_mode()

    s1 = load_script1()
    conn = s1.connect_db()
    today = date.today()
    if args.force:
        dates = list(s1.window_dates(today))
    else:
        dates = list(s1.uncovered_dates(conn, today))
    if not dates:
        log("Nothing new to search: every day in the last 5 days is already covered.")
        return 0
    after, before_excl = dates[0], dates[-1] + timedelta(days=1)
    log(f"Days to search: {', '.join(d.strftime('%d %b') for d in dates)}  (after:{after} before:{before_excl})")

    def record_days_covered(state: State | None = None) -> None:
        run_id = s1.new_run_id()
        conn.execute(
            "INSERT INTO search_runs(run_id, created_at, after_date, before_date, dates_json) VALUES (?, ?, ?, ?, ?)",
            (run_id, s1.now_iso(), after.isoformat(), before_excl.isoformat(),
             json.dumps([d.isoformat() for d in dates])),
        )
        conn.commit()
        s1.mark_dates_covered(conn, dates, run_id)
        if state is not None:
            state.clear()
        else:
            State(f"{after}|{before_excl}").clear()
        log(f"Recorded {len(dates)} day(s) as covered. Next: run Script 2, then Script 3.")

    if args.mark_covered:
        if args.no_record or args.force or args.test:
            log("--mark-covered cannot be combined with --no-record / --force / --test.")
            return 1
        record_days_covered()
        return 0

    if args.test:
        log("TEST RUN: only " + ", ".join(TEST_CARDS) + " - the days will NOT be recorded as covered.")
    items, notes = build_plan(s1, conn, after, before_excl, max(1, args.pages), args.include_red, args.only,
                              TEST_CARDS if args.test else ())
    if args.test:
        notes = [n for n in notes if any(n.startswith(c) for c in TEST_CARDS)]
    for n in notes:
        log(f"note: {n}")
    cards = list(dict.fromkeys(i.card for i in items))
    log(f"Cards: {len(cards)} | pages to open: up to {len(items)}")
    if args.dry_run:
        for c in cards:
            print("  -", c)
        print("\nFirst query:\n ", urllib.parse.unquote_plus(items[0].url) if items else "(none)")
        return 0
    if not items:
        log("No cards selected.")
        return 0
    if not SETUP_MARKER.exists():
        log("The automation browser has not been set up yet. Run RUN_07A_Setup_Browser.bat once first.")
        return 1

    STAGING.mkdir(exist_ok=True)
    clean_old_rejected()
    state = State(f"{after}|{before_excl}", fresh=args.reset)
    start_edge()
    driver = attach()
    runner = Runner(driver, items, state, ROOT, (args.delay_min, args.delay_max), args.save_mode)
    interrupted = False
    try:
        runner.run()
    except KeyboardInterrupt:
        interrupted = True
        log("Stopped. What you already saved stays. The browser stays open.")
    except BrowserGone:
        interrupted = True
        log("The browser window was closed. What you already saved stays.")

    done = [i for i in items if state.done.get(i.key) in ("saved", "empty", "n/a")]
    saved = sum(1 for i in items if state.done.get(i.key) == "saved")
    left = [i for i in items if i not in done]
    print("\n" + "=" * 70)
    log(f"Finished: {saved} page(s) saved to the project root, "
        f"{sum(1 for i in items if state.done.get(i.key) == 'empty')} empty, {len(left)} not done")
    for i in left:
        print(f"   not done: {i.card} (page {i.page})")

    can_record = not (args.no_record or args.force or args.test)
    if not can_record:
        log("Days NOT recorded as covered (--no-record / --force / --test).")
        return 1 if interrupted else 0

    # Default YES when stopping early or some pages left: treat downloads as the completed set
    # so tomorrow's run does not search the same days again.
    if interrupted or left:
        prompt = ("Stopped early. Mark these days as covered with what you have downloaded? "
                  "(Y/n) " if interrupted else
                  "Some pages are not done. Mark the days as covered anyway? (Y/n) ")
        answer = input(prompt).strip().lower()
        record = answer in ("", "y", "yes")
    else:
        record = True
    if record:
        record_days_covered(state)
    else:
        log("Days NOT recorded as covered. Run again to finish, or later: "
            "python run_search_and_save.py --mark-covered")
    return 1 if interrupted else 0


if __name__ == "__main__":
    sys.exit(main())
