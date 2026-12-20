"""
Watchdog for Scripts 2 and 3: runs the script, shows its output, and restarts it when it hangs or crashes.

    python shared\\watchdog.py --name "Script 3" -- 03_...\\scrape_linkedin_posts_missing_email_then_send.py [args]

- Hung = the script printed nothing for HANG_MINUTES. The script and everything it started (msedgedriver,
  the InPrivate Edge) are killed, then it is started again.
- Crashed = it ended with an error. It is started again.
- Finished normally (exit code 0) or stopped with Ctrl+C: no restart.
- At most MAX_RESTARTS restarts, RESTART_WAIT seconds apart.

The scripts carry on from where they stopped (Script 3 skips posts already read today; Script 2 skips HTML
already imported; sent emails are never sent again). LINKEDIN_RUN_STARTED is the same for every restart,
so a restarted script sends only what is left of the 10-per-run limit.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.common import RUN_STARTED_ENV, now_iso  # noqa: E402

HANG_MINUTES = 10
MAX_RESTARTS = 5
RESTART_WAIT = 30
LOG_DIR = ROOT / "data" / "logs"


class Child:
    def __init__(self, cmd: list[str], env: dict, log_path: Path):
        self.last_output = time.time()
        self.log_path = log_path
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=ROOT)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        with self.log_path.open("a", encoding="utf-8") as log:
            for raw in iter(self.proc.stdout.readline, b""):
                self.last_output = time.time()
                line = raw.decode("utf-8", errors="replace")
                sys.stdout.write(line)
                sys.stdout.flush()
                log.write(line)
                log.flush()

    def kill(self) -> None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    argv = sys.argv[1:]
    if "--" not in argv:
        print(__doc__)
        return 2
    cut = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="script")
    ap.add_argument("--hang-minutes", type=float, default=HANG_MINUTES)
    opts = ap.parse_args(argv[:cut])
    cmd = [sys.executable, "-u", *argv[cut + 1:]]

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{opts.name.replace(' ', '_')}_{date.today().isoformat()}.log"

    def say(msg: str) -> None:
        line = f"[watchdog {datetime.now():%H:%M:%S}] {msg}"
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8") as log:
            log.write(line + "\n")

    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    env.setdefault(RUN_STARTED_ENV, now_iso())
    hang = opts.hang_minutes * 60
    restarts = 0
    while True:
        child = Child(cmd, env, log_path)
        try:
            while child.proc.poll() is None and time.time() - child.last_output < hang:
                time.sleep(2)
        except KeyboardInterrupt:
            child.kill()
            say(f"{opts.name} stopped by you (Ctrl+C) - not restarting.")
            return 130
        code = child.proc.poll()
        if code is None:
            say(f"{opts.name} printed nothing for {opts.hang_minutes:g} min - it looks hung. "
                "Closing it (and its Edge).")
            child.kill()
        elif code == 0:
            return 0
        else:
            say(f"{opts.name} ended with an error (exit code {code}).")
        restarts += 1
        if restarts > MAX_RESTARTS:
            say(f"Restarted {MAX_RESTARTS} times already - giving up. What was done is kept.")
            return code or 4
        say(f"Starting {opts.name} again in {RESTART_WAIT}s ({restarts}/{MAX_RESTARTS}); "
            "it carries on from where it stopped.")
        try:
            time.sleep(RESTART_WAIT)
        except KeyboardInterrupt:
            say("Stopped by you (Ctrl+C).")
            return 130


if __name__ == "__main__":
    sys.exit(main())
