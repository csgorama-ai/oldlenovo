"""
Watchdog for Script 10 (used by RUN_10N, the overnight launcher).

Starts run_split_title_hiring_batched.py as a child process and keeps an eye on it:
- Script 10 writes its log at least every few minutes (even during the longest breaks). If the log is
  silent for HANG_MINUTES, Script 10 is frozen: it is ended together with the automation Edge, and
  started again.
- Script 10 crashed (or stopped after too many errors): started again.
- Google block: Script 10 saves its tabs, closes Edge, rests and quits with exit code 5; it is started
  again at once and carries on with the next query (the blocked one is dropped).
- Finished, Q pressed, or stopped on purpose (auto-save off, blocked too long): not restarted.
  Internet down does not stop Script 10: it waits and carries on with the same query.
A restarted Script 10 resumes from its run_state.json, so finished pages are not searched again.
The start date is pinned (--today), so a restart after midnight searches the same days.

Unfinished run (stopped, power cut, PC restarted): the start date is kept in session.json, and the
next start of any RUN_10 launcher carries on from where it stopped - even on a later day.
--reset starts a new run instead.

Arguments are passed on to Script 10 (e.g. --overnight --force).
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "run_split_title_hiring_batched.py"
LOG_DIR = HERE / "logs"
STATE_FILE = HERE / "run_state.json"            # Script 10's progress (pages saved / empty / dropped)
SESSION_FILE = HERE / "session.json"            # the start date of an unfinished run

HANG_MINUTES = 15               # no new line in Script 10's log for this long -> frozen
MAX_RESTARTS = 8
RESTART_WAIT = (60, 120)
CHECK_EVERY = 10                # seconds
MAX_BLOCK_RESTARTS = 300        # quit-and-start-again after Google blocks (Script 10 limits this itself too)
EXIT_FINISHED, EXIT_QUIT, EXIT_STOPPED, EXIT_RESTART = 0, 1, 3, 5


def wlog(msg: str, day: str) -> None:
    line = f"{datetime.now():%H:%M:%S}  [watchdog] {msg}"
    print(line, flush=True)
    try:
        LOG_DIR.mkdir(exist_ok=True)
        with (LOG_DIR / f"watchdog_{day}.log").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


def kill_automation_edge() -> None:
    sys.path.insert(0, str(HERE))
    try:
        import run_split_title_hiring_batched as s10
        s10.kill_profile_edge()
    except Exception:  # noqa: BLE001
        pass


def keep_pc_awake() -> None:
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    except Exception:  # noqa: BLE001
        pass


def watch(proc: subprocess.Popen, log_file: Path, day: str) -> str:
    """Returns 'exit' when the child ended, 'hang' when its log went silent."""
    started = time.time()
    last_note = started
    while True:
        if proc.poll() is not None:
            return "exit"
        try:
            beat = max(started, log_file.stat().st_mtime)
        except OSError:
            beat = started
        silent = time.time() - beat
        if silent > HANG_MINUTES * 60:
            return "hang"
        if time.time() - last_note > 1800:
            last_note = time.time()
            wlog(f"Script 10 is running (last log line {silent / 60:.0f} min ago)", day)
        time.sleep(CHECK_EVERY)


def read_session() -> str | None:
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))["today"]
    except (OSError, ValueError, KeyError):
        return None


def pages_done() -> int:
    try:
        done = json.loads(STATE_FILE.read_text(encoding="utf-8")).get("done", {})
        return sum(1 for v in done.values() if v in ("saved", "empty", "n/a", "blocked"))
    except (OSError, ValueError):
        return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = sys.argv[1:]
    dry = "--dry-run" in args
    reset = "--reset" in args
    pinned = next((a.split("=", 1)[1] for a in args if a.startswith("--today=")), None)
    resumed = None if (pinned or reset or dry) else read_session()
    day = pinned or resumed or date.today().isoformat()
    if not pinned:
        args.append(f"--today={day}")
    if resumed:
        wlog(f"Resuming the unfinished run that started on {day} ({pages_done()} page(s) already done). "
             "To start a new run instead: add --reset", day)
    elif reset:
        SESSION_FILE.unlink(missing_ok=True)
        wlog("--reset: starting a new run (earlier progress forgotten)", day)
    if not dry:
        SESSION_FILE.write_text(json.dumps({"today": day}), encoding="utf-8")
    keep_pc_awake()
    code = supervise(args, day)
    if not dry and (code == EXIT_FINISHED or not STATE_FILE.exists()):
        SESSION_FILE.unlink(missing_ok=True)
    elif not dry:
        wlog(f"The run is not finished ({pages_done()} page(s) done). Starting this launcher again "
             f"carries on from where it stopped (dates of {day}).", day)
    return code


def supervise(args: list[str], day: str) -> int:
    log_file = LOG_DIR / f"run_{day}.log"
    wlog(f"watching Script 10 (frozen = no log line for {HANG_MINUTES} min; up to {MAX_RESTARTS} restarts)", day)
    restarts = block_restarts = 0
    while True:
        proc = subprocess.Popen([sys.executable, str(SCRIPT), *args])
        if "--reset" in args:
            args.remove("--reset")         # only the first session forgets earlier progress
        try:
            how = watch(proc, log_file, day)
        except KeyboardInterrupt:
            kill_tree(proc.pid)
            wlog("stopped by you (Ctrl+C)", day)
            return EXIT_QUIT
        if how == "hang":
            wlog(f"Script 10 wrote nothing for {HANG_MINUTES} min - it looks frozen. Ending it and the automation Edge.", day)
            kill_tree(proc.pid)
            kill_automation_edge()
            code = None
        else:
            code = proc.returncode
            if code == EXIT_FINISHED:
                wlog("Script 10 finished.", day)
                return 0
            if code == EXIT_QUIT:
                wlog("Script 10 was stopped (Q) or could not start - not restarting.", day)
                return code
            if code == EXIT_STOPPED:
                wlog("Script 10 stopped on purpose (see its log) - not restarting.", day)
                return code
            if code == EXIT_RESTART:
                block_restarts += 1
                if block_restarts > MAX_BLOCK_RESTARTS:
                    wlog(f"{MAX_BLOCK_RESTARTS} restarts after Google blocks - giving up. What is saved stays.", day)
                    return EXIT_STOPPED
                wlog(f"Google block: new session of Script 10, carrying on with the next query (block restart {block_restarts})", day)
                continue
            wlog(f"Script 10 ended unexpectedly (exit code {code}).", day)
        restarts += 1
        if restarts > MAX_RESTARTS:
            wlog(f"Restarted {MAX_RESTARTS} times already - giving up. What is saved stays.", day)
            return 4
        wait = random.uniform(*RESTART_WAIT)
        wlog(f"restart {restarts}/{MAX_RESTARTS} in {wait:.0f}s (it resumes where it stopped)", day)
        try:
            time.sleep(wait)
        except KeyboardInterrupt:
            wlog("stopped by you (Ctrl+C)", day)
            return EXIT_QUIT


if __name__ == "__main__":
    sys.exit(main())
