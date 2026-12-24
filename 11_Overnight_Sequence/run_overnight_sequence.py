"""
Script 11 - the whole night in one go, nobody at the PC:

  1. Script 10 overnight  (10_...\\watchdog_10.py --overnight): searches + SingleFile saves, pages go to the
                          project root; the days are marked covered when it finishes
  2. Script 2             (under shared\\watchdog.py): imports the new pages, sends up to 10 applications
  3. Script 3             (under shared\\watchdog.py): reads the posts without an email, sends up to 10

Each script keeps its own watchdog (hang / crash restarts, carries on where it stopped). Scripts 2 and 3 run
even when Script 10 ended early, so whatever was saved is still used. The PC is kept awake until the end.
Ctrl+C stops the whole sequence.

Arguments are passed on to Script 10 (e.g. --force, --batch 6). --dry-run: Script 10 shows its plan
(no browser) and the Script 2 / 3 commands are only listed - nothing is sent.
"""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOG_DIR = HERE / "logs"
PY = sys.executable
sys.path.insert(0, str(ROOT))
from shared.common import wait_for_internet  # noqa: E402


def keep_pc_awake() -> None:
    try:
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # CONTINUOUS | SYSTEM_REQUIRED
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    args = sys.argv[1:]
    dry = "--dry-run" in args
    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"sequence_{datetime.now():%Y-%m-%d}.log"

    def say(msg: str) -> None:
        line = f"{datetime.now():%H:%M:%S}  [Script 11] {msg}"
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    watchdog = str(ROOT / "shared" / "watchdog.py")
    steps = [
        ("Script 10 overnight (searches + saves)",
         [PY, str(ROOT / "10_Split_Title_Hiring_Batched_Launcher" / "watchdog_10.py"), "--overnight", *args]),
        ("Script 2 (emails from Google snippets, max 10)",
         [PY, watchdog, "--name", "Script 2", "--",
          str(ROOT / "02_Send_Emails_From_Google_HTML" / "send_emails_from_linkedin_post_html.py")]),
        ("Script 3 (read posts without an email, then send max 10)",
         [PY, watchdog, "--name", "Script 3", "--",
          str(ROOT / "03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send"
              / "scrape_linkedin_posts_missing_email_then_send.py")]),
    ]

    keep_pc_awake()
    say("Overnight sequence: Script 10 -> Script 2 -> Script 3" + ("   [DRY RUN]" if dry else ""))
    results = []
    try:
        for n, (name, cmd) in enumerate(steps, 1):
            if dry and n > 1:
                say(f"would run step {n}: {name}")
                say("    " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
                continue
            say(f"=== step {n} of {len(steps)}: {name} ===")
            if not dry:
                wait_for_internet(say)
            start = time.time()
            code = subprocess.run(cmd, cwd=ROOT).returncode
            mins = (time.time() - start) / 60
            say(f"step {n} finished with exit code {code} after {mins:.0f} min")
            results.append((name, code, mins))
            if n == 1 and code != 0:
                say("Script 10 did not finish normally - Scripts 2 and 3 still run on whatever was saved.")
    except KeyboardInterrupt:
        say("stopped by you (Ctrl+C) - the rest of the sequence is not run.")
        return 1

    say("=== summary ===")
    for name, code, mins in results:
        say(f"  {'OK    ' if code == 0 else 'FAILED'}  {name}  ({mins:.0f} min)"
            + ("" if code == 0 else f"  exit code {code}"))
    say("Logs: 10_...\\logs\\run_<date>.log + watchdog_<date>.log, data\\logs\\Script_2_<date>.log, "
        f"data\\logs\\Script_3_<date>.log, {log_path.relative_to(ROOT)}")
    return 0 if all(code == 0 for _, code, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
