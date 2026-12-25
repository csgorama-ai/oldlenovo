# LinkedIn List in Google Search — recruitment tooling

Scripts (each with its own launcher) for:

1. Generating the Google-search dashboard for **uncovered** dates (max 5-day window)
2. Sending job-application emails from saved **LinkedIn-Post\*.html** pages that already show emails
3. Opening LinkedIn posts **without** snippet emails in Edge InPrivate, scraping the post text, then sending applications
4. Generating an **HTML status report** (tables) from the SQLite database
5. Moving saved pages and covered dates between PCs
6. Finding campus TPO contacts
7. Running the Script 1 searches in Edge by itself and saving the result pages with SingleFile
9. Script 7 with **each job title as its own query**
10. Script 9 with **each hiring word split too**, opened in batches of 8 tabs; can run **overnight, unattended**

SQLite database: `data/linkedin_recruitment.db`  
Gmail app-password JSON: `email_config729.json` (copy from `Claudes\EmailJson` if missing; not committed)  
CV attachment: `Profile Sandeep Dec.docx`  
From address: `jainsandeep729@gmail.com`

---

## Folder map

| Folder | Launcher | What it does |
| --- | --- | --- |
| `01_Generate_Search_Date_Range\` | `RUN_01_Generate_LinkedIn_Google_Search_Dashboard_For_Uncovered_Dates.bat` | Always overwrites `Open-LinkedIn-Recruitment-Search.ps1` + `.bat` (in this folder and project root) for uncovered dates, then opens the Edge dashboard |
| `02_Send_Emails_From_Google_HTML\` | `RUN_02_Send_Job_Application_Emails_From_LinkedIn_Post_HTML_Files.bat` | Parses new `LinkedIn-Post*.html` files, queues snippet emails, sends **max 10** per cycle |
| `03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send\` | `RUN_03_Open_LinkedIn_Posts_Without_Email_In_Edge_Scrape_Then_Send_Applications.bat` | Edge InPrivate scrape for posts lacking emails → day file → send **max 10** |
| `04_Generate_Status_Report\` | `RUN_04_Generate_LinkedIn_Recruitment_Status_Report_HTML.bat` | Builds an HTML report with summary cards and tables; opens it in Edge |
| `05_Transfer_Between_PCs\` | `RUN_05A` / `RUN_05B` / `RUN_05C` | Packs saved HTML and covered dates (or dates only) into a zip; unpacks and merges them on the other PC |
| `06_TPO_Campus_Contacts\` | `RUN_06A` / `RUN_06B` | Opens the TPO Google search; extracts TPO contacts from the saved pages |
| `07_Automated_Search_Launcher\` | `RUN_07A_Setup_Browser.bat` (once), `RUN_07B_Run_Daily_Searches.bat`, `RUN_07T_Test_4_Cards.bat` | Opens every job-role search (pages 1–3) in Edge; you click SingleFile "Save all tabs"; pages go to the project root |
| `09_Split_Title_Search_Launcher\` | `RUN_09B_Run_Split_Title_Searches.bat`, `RUN_09T_Test_AI_Titles.bat` | Same as Script 7, but one query per job title |
| `10_Split_Title_Hiring_Batched_Launcher\` | `RUN_10B_Run_Split_Title_Hiring_Batched.bat`, `RUN_10N_Overnight_Unattended.bat`, `RUN_10T_Test_AI_Titles.bat` | One query per job title **and** hiring word, 8 tabs per batch, watchdog, overnight mode |
| `11_Overnight_Sequence\` | `RUN_11_Overnight_Script10_then_2_then_3.bat` | The whole night unattended: Script 10 overnight, then Script 2, then Script 3 |

Shared code: `shared/common.py`

---

## Typical daily workflow

1. Get the Google result pages into this project folder as `LinkedIn-Post (....).html`, either:
   - by hand: run **Script 1** launcher → dashboard opens in Edge → open the Google role cards → save the result pages, or
   - automatically: run **Script 7, 9 or 10** (Script 10 can run overnight; see below).
2. Run **Script 2** launcher → sends applications for snippets that already contain `@email` addresses (up to 10).
3. Run **Script 3** launcher → for snippets without emails, opens each LinkedIn post briefly in Edge InPrivate, appends text to `data/scraped_posts/linkedin_posts_YYYY-MM-DD.txt`, then sends up to 10. After Script 3 finishes its HTML work, processed `LinkedIn-Post*.html` files are moved to `archive/LinkedIn-Post_HTML/` (including same-day re-runs).

The Script 2 and 3 launchers run the script under `shared\watchdog.py`. If the script prints nothing for 10 minutes (hung) or crashes, the watchdog closes it, together with any Edge it opened, and starts it again, up to 5 times. It carries on from where it stopped:
- **Script 3** skips posts already read today and queues each post's emails as soon as it is read. Posts whose read failed (for example Edge ran out of memory) are tried again, even if their HTML page has been archived. A crashed Edge tab is replaced by a fresh Edge on the spot, and Edge is restarted every 10 posts to keep memory low.
- **Script 2** skips HTML files already imported.
- **Both** never send an address twice. The 10-per-run limit counts across restarts: a run that sent 4 before a restart sends at most 6 more.
- **Not eligible:** Scripts 2 and 3 skip a post if "green card" or the word SAP appears anywhere in the job post, not only in the title. The check reads the title, the saved snippet, and the full scraped post when Script 3 has read it. It does not call DeepSeek. A post that requires US citizenship or GC-EAD is skipped the same way. Those roles are not applied to.
- **Bulk email lists:** a post with more than two email IDs is not used. Comments and other posts shown under it are not counted. Those bulk lists are usually not serious applications.
- **Internet down or dead slow:** Scripts 2 and 3 pause when the connection is down or slower than **128 kbps**. They keep the current email or LinkedIn post, and carry on with that same item when the speed recovers. A send that failed only because the internet was down or too slow is not marked failed. The speed check downloads 32 KB and reuses a good result for 3 minutes.

Logs: `data\logs\Script_2_<date>.log` and `data\logs\Script_3_<date>.log`.

Re-run Script 2 or 3 later the same day to send the **next** 10 pending emails. Already-imported HTML is not re-parsed. Edge re-opens only posts that are still missing from today’s scrape file (or with `--force-rescrape`).

---

## Script 1 — date window rules

- Window = last **5** calendar days **excluding today**.  
  Example: today = 25 Nov → candidates are **20, 21, 22, 23, 24** Nov.
- Google `after:` and `before:` are both exclusive. Queries use `after:` = first search day **minus 1**, and `before:` = last search day **plus 1**.  
  Example: today = 19 Dec, search yesterday only → `after:2026-12-17 before:2026-12-19`. `after:2026-12-18 before:2026-12-19` is an empty range.
- Covered dates are stored in `covered_search_dates`. Script 1 records them when it generates the dashboard; Scripts 7, 9 and 10 record them at the **end** of the browser run (see "When the days are recorded" below). Scripts 2 and 3 never touch the dates.
- A new run only includes uncovered days in that window (so it may be fewer than 5).
- Example: if 20–21 were already covered, the next run targets **22–24** only.
- Always overwrites (even if the window is already covered — then it reuses the last run):
  - `linkedin_recruitment_searches.html` (built in Python)
  - `Open-LinkedIn-Recruitment-Search.ps1` (opens that HTML in Edge)
  - `Open-LinkedIn-Recruitment-Search.bat`
  - written into `01_Generate_Search_Date_Range\` and mirrored to the project root

Useful flags:

```bat
python 01_Generate_Search_Date_Range\generate_search_date_range.py --dry-run
python 01_Generate_Search_Date_Range\generate_search_date_range.py --no-open
```

---

## Script 2 — HTML snippet emails

- Only files whose names start with `LinkedIn-Post` and end with `.html`.
- Each file is imported **once** (`processed_html_files`).
- Cool-down between emails: **60 seconds** (see `EMAIL_COOLDOWN_SECONDS` in `shared/common.py`).
- Hard cap: **10 emails per cycle**.
- Write-up is intentionally short (Google snippets lack full context). CV is attached.

Useful flags:

```bat
python 02_Send_Emails_From_Google_HTML\send_emails_from_linkedin_post_html.py --dry-run
python 02_Send_Emails_From_Google_HTML\send_emails_from_linkedin_post_html.py --import-only
python 02_Send_Emails_From_Google_HTML\send_emails_from_linkedin_post_html.py --send-only
```

---

## Script 3 — LinkedIn posts without snippet emails

- Finds result cards that have a LinkedIn post URL but **no** email in the Google snippet.
- Opens Microsoft Edge **InPrivate** (no login). Waits ~2 seconds and copies visible post text.
- Verified workable: post body (including emails) is usually readable before the login wall matters.
- All posts for a calendar day go into **one** file:  
  `data/scraped_posts/linkedin_posts_YYYY-MM-DD.txt` (not cumulative across days).
- Skips posts already in an earlier day's scrape file (Scripts 7, 9 and 10 overlap and find the same posts again). `--force-rescrape` opens them anyway.
- Marks the day in `linkedin_scrape_days`. Re-running the same day still Edge-opens any **new** no-email posts from remaining HTML; otherwise only sends more pending mail.
- After Script 3’s HTML work (not `--send-only`), moves **processed** root `LinkedIn-Post*.html` files into `archive/LinkedIn-Post_HTML/`.
- Same 10/cycle + 60s cooldown rules as Script 2.

Useful flags:

```bat
python 03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send\scrape_linkedin_posts_missing_email_then_send.py --dry-run
python 03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send\scrape_linkedin_posts_missing_email_then_send.py --scrape-only
python 03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send\scrape_linkedin_posts_missing_email_then_send.py --send-only
python 03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send\scrape_linkedin_posts_missing_email_then_send.py --max-posts 3
python 03_Scrape_LinkedIn_Posts_Missing_Email_Then_Send\scrape_linkedin_posts_missing_email_then_send.py --force-rescrape
```


---

## Script 4 — HTML status report

- Launcher: `04_Generate_Status_Report\RUN_04_Generate_LinkedIn_Recruitment_Status_Report_HTML.bat`
- Writes `data/reports/status_report_YYYY-MM-DD_HH-MM-SS.html`
- Also updates `data/reports/status_report_latest.html`
- Includes summary cards plus tables for: 5-day window coverage, email queue by source, email detail, processed HTML files, scrape days, Script 1 runs, the current Script 10 cycle's time taken with a breakup, and that cycle's soft blocks and hard blocks. A CAPTCHA counts as a hard block. A Google-block restart, or a watchdog restart that resumes saved pages, stays inside the same cycle. The time breakup covers searching and saving, pauses between queries, soft-block cooldowns, rests between batches, CAPTCHA waits, Google-block rests, and internet waits. If Script 11 was used, the report also lists how long each overnight step took.
- Opens the report in Edge unless you pass `--no-open`

```bat
python 04_Generate_Status_Report\generate_status_report.py --no-open
```

---

## Scripts 7, 9 and 10 — automated searches with SingleFile

All three use the same Edge window (its own profile, `07_Automated_Search_Launcher\edge_profile`, debug port 9333) and the same SingleFile download folder (`07_Automated_Search_Launcher\downloads`). Each saved file is checked (right search, right page, real results) and moved to the project root as `LinkedIn-Post (...).html`, ready for Scripts 2 and 3. Unwanted files (wrong page, duplicate, CAPTCHA, no results) go to the script's `rejected\` folder.

One-time setup: `07_Automated_Search_Launcher\RUN_07A_Setup_Browser.bat` (sign in to Google, install SingleFile).

| Script | One query is | Tabs |
| --- | --- | --- |
| 7 | a whole card: all its job titles OR-ed, all hiring words OR-ed | all at once, then "Save all tabs" |
| 9 | one job title, all hiring words OR-ed | all at once, then "Save all tabs" |
| 10 | one job title + one hiring word (`hiring`, `"looking for"`, `opening`) | 8 per batch (`--batch N`) |

The CV clause (`"send CV" OR ... OR "apply here"`) is the same in all three. Scripts 9 and 10 load Script 7's file unchanged and replace only the parts that differ; each keeps its own `run_state.json`, `logs\` and `rejected\`.

The scripts overlap (the same post can be found by Scripts 7, 9 and 10, or by two hiring words). That is handled downstream: an email address is never queued twice, and Script 3 skips posts already scraped on an earlier day.

Keys while a script waits: `S` skip, `R` reload, `E` accept a soft-block page as empty, `D` stop waiting for the save, `Q` / Ctrl+C stop.

Useful flags (all three): `--dry-run`, `--only "AI Program Manager"`, `--no-record` (do not mark the days covered), `--force` (search days already covered; they are then not recorded again), `--reset` (forget the saved progress of the current run), `--mark-covered` (mark the days without searching).

### Script 10 — batches

1. Opens 8 result tabs.
2. Saves them (attended: it beeps, you right-click SingleFile > "Save all tabs"; overnight: SingleFile auto-save saves each tab as it loads).
3. Waits until every file of the batch has arrived, closes those tabs.
4. Rests a random **2–4 minutes**, then opens the next 8.

The terminal prints a line that is easy to spot: `>>> PROGRESS 14%   52 of 372 pages done, 320 left`. It appears at the start, before each query, during each rest, and at the end. The percentage is pages finished in this window (saved, empty, skipped, or dropped).

### Script 10 — overnight, unattended (`RUN_10N_Overnight_Unattended.bat`)

Pacing is slower and more irregular than an attended run, because the whole night is available:

| | Attended (`RUN_10B`) | Overnight (`RUN_10N`) |
| --- | --- | --- |
| Between queries | 8–20 s | 20–45 s |
| Tabs per batch | 8 | 6 |
| Between batches | 2–4 min | 4 min |
| After a Google block | 2 min, then a new session | 2 min, then a new session |
| After a CAPTCHA | 2 min, the same each time | 2 min, the same each time |
| After Google has pushed back | 20–40 s between queries, 4 tabs per batch, 4–7 min between batches | 45–90 s between queries, 3 tabs per batch, 4 min between batches |

An overnight Script 10 run takes roughly 4½–6 hours (about 124 queries, 160–200 pages). Started at 9 pm, it normally finishes around 2–3 am.

Before you leave it: in the automation Edge, right-click the SingleFile button > **Auto-save** > all tabs. If auto-save is off, two batches in a row bring no files and the run stops.

What it handles by itself:

- **CAPTCHA ("I'm not a robot"):** **4 beeps**, the only beeps of an overnight run. Tick the box in the automation Edge within **2 minutes** and the run carries on with that query. If nobody ticks it, the query is dropped, Edge is closed, and the next session waits **2 minutes**. A later CAPTCHA waits the same 2 minutes; the wait does not grow. After a CAPTCHA, the rest of that window uses the slower pace in the table above. Overnight, blocked non-stop for **6 hours**: the run stops.
- **"No results" / soft block page:** the query is **not reloaded or tried again** in this run (some queries are skipped on purpose). A control search that always has results tells whether Google is blocking: if the control search works, the query is marked done and the run moves on; if it is blocked too, it is a Google block (next point). A control search that worked is not repeated for 15 minutes. **3 first pages in a row with no results** are treated as an early warning: open tabs are saved and closed, a **2-minute** gap, and the slower pace is used for the rest of that window.
- **Google block** (soft block, page never loads): the blocked query is **dropped** (never tried again for these days). The open tabs are saved first, Edge is closed, a **2-minute** rest, then a new session opens a new Edge and carries on with the **next** query. 3 blocks in a row still wait 2 minutes. Every Google-block wait is 2 minutes. Blocked non-stop for 3 hours: the run stops.
- **Internet down or dead slow:** pauses when the connection is down or slower than **128 kbps**, and keeps the current query. When the speed recovers, that same query is tried again. The query is not dropped, and the wait does not stop after 3 hours.
- **Edge crash, hang or refusing to close:** Edge is restarted (killed if needed) and the query is tried again.
- **Google consent page:** dismissed.
- **Script 7, 9 or another Script 10 still running:** waits until it has finished.
- **PC sleep:** the PC is kept awake while it runs.

### Script 10 — watchdog (`watchdog_10.py`)

Every `RUN_10` launcher starts Script 10 through the watchdog. It restarts Script 10 after a Google block (at once), after a crash (up to 8 times, after 1–2 minutes), and when the log has been silent for 15 minutes (frozen: Script 10 and the automation Edge are killed first). It does not restart after a normal finish or a deliberate stop.

### Picking up where it left off

Progress is saved per page in `run_state.json` (saved / empty / dropped), so no session or restart ever starts from the beginning; every session either saves pages or drops one blocked query, so the run always finishes.

If the whole run is cut off (Q, power cut, PC restart), the start date is kept in `session.json`. The next start of any `RUN_10` launcher, even on a later day, carries on with the **same dates** and skips everything already done. When the run finishes, `session.json` is removed and the next start is a normal new run. Add `--reset` to abandon an unfinished run.

Logs: `10_Split_Title_Hiring_Batched_Launcher\logs\run_<start date>.log` and `watchdog_<start date>.log`.

### Script 11 — the whole night in one launcher

`11_Overnight_Sequence\RUN_11_Overnight_Script10_then_2_then_3.bat` runs, with nobody at the PC:

1. **Script 10 overnight** (same as `RUN_10N`, with its watchdog): searches and saves, about 4½–6 hours. The status report shows the time taken and a breakup.
2. **Script 2** (with its watchdog): imports the new pages and **sends** up to 10 applications.
3. **Script 3** (with its watchdog): reads the posts without an email and **sends** up to 10 applications.

The emails go out as soon as Script 10 has finished. Scripts 2 and 3 run even if Script 10 ended early, on whatever was saved. If the internet is down or slower than 128 kbps before a step starts, Script 11 waits and starts that step when the speed recovers. The PC is kept awake until the end; Ctrl+C stops the whole sequence. Arguments are passed on to Script 10 (e.g. `--force`). `--dry-run` shows Script 10's plan (no browser) and only lists the Script 2 / 3 commands; nothing is sent.

Before you leave: switch on SingleFile auto-save in the automation Edge (see Script 10 overnight above).

Logs: `11_Overnight_Sequence\logs\sequence_<date>.log` (summary), plus each script's own log.

### When the days are recorded

The browser script (7, 9 or 10) marks the days covered **when its run finishes**, not when it starts. Stopped early: attended, it asks (default Yes); overnight, it does not mark them, so the next start resumes.

The start date is fixed for the whole run, so going past midnight changes nothing. Example: start Script 10 at 9 pm on 20 Dec → it searches 15–19 Dec → finishes after midnight → 15–19 Dec are marked covered. Next morning you run Scripts 2 and 3 on the saved pages. The next browser run on 21 Dec searches only 20 Dec (16–19 are covered).

If Script 7 or 9 has already covered the days, start Script 10 with `--force` to search the same days again.

---

## Database tracking

| Table | Purpose |
| --- | --- |
| `covered_search_dates` | Which calendar days have been searched (Script 1 dashboard, or a finished Script 7 / 9 / 10 run) |
| `search_runs` | History of Script 1 generations and Script 7 / 9 / 10 runs |
| `processed_html_files` | Which `LinkedIn-Post*.html` files Script 2 already imported |
| `email_queue` | Pending / sent / failed applications (`source` = `html_snippet` or `linkedin_scrape`) |
| `linkedin_scrape_days` | Whether Script 3’s Edge scrape already finished for a date |

An address that was already **sent** will not be queued again.

---

## Requirements

- Python 3 with `selenium` (Edge WebDriver is resolved by Selenium Manager)
- Microsoft Edge installed
- `email_config729.json` in this project folder with the Gmail app password for `jainsandeep729@gmail.com`
- `Profile Sandeep Dec.docx` in this project folder

---

## Safety notes

- Launchers **do** send real email when you run Script 2 / 3 without `--dry-run`.
- LinkedIn is opened **without** logging in (InPrivate). Do not add a logged-in profile path.
- App password JSON is gitignored — do not commit it.
