# LinkedIn List in Google Search — recruitment tooling

Four scripts (each with its own launcher) for:

1. Generating the Google-search dashboard for **uncovered** dates (max 5-day window)
2. Sending job-application emails from saved **LinkedIn-Post\*.html** pages that already show emails
3. Opening LinkedIn posts **without** snippet emails in Edge InPrivate, scraping the post text, then sending applications
4. Generating an **HTML status report** (tables) from the SQLite database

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

Shared code: `shared/common.py`

---

## Typical daily workflow

1. Run **Script 1** launcher → dashboard opens in Edge → open the Google role cards → save result pages as `LinkedIn-Post (....).html` into this project folder.
2. Run **Script 2** launcher → sends applications for snippets that already contain `@email` addresses (up to 10).
3. Run **Script 3** launcher → for snippets without emails, opens each LinkedIn post briefly in Edge InPrivate, appends text to `data/scraped_posts/linkedin_posts_YYYY-MM-DD.txt`, then sends up to 10. After Script 3 finishes its HTML work, processed `LinkedIn-Post*.html` files are moved to `archive/LinkedIn-Post_HTML/` (including same-day re-runs).

Re-run Script 2 or 3 later the same day to send the **next** 10 pending emails. Already-imported HTML is not re-parsed. Edge re-opens only posts that are still missing from today’s scrape file (or with `--force-rescrape`).

---

## Script 1 — date window rules

- Window = last **5** calendar days **excluding today**.  
  Example: today = 25 Nov → candidates are **20, 21, 22, 23, 24** Nov.
- Google `after:` and `before:` are both exclusive. Queries use `after:` = first search day **minus 1**, and `before:` = last search day **plus 1**.  
  Example: today = 19 Dec, search yesterday only → `after:2026-12-17 before:2026-12-19`. `after:2026-12-18 before:2026-12-19` is an empty range.
- Covered dates are stored in `covered_search_dates`.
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
- Includes summary cards plus tables for: 5-day window coverage, email queue by source, email detail, processed HTML files, scrape days, and Script 1 runs
- Opens the report in Edge unless you pass `--no-open`

```bat
python 04_Generate_Status_Report\generate_status_report.py --no-open
```

---

## Database tracking

| Table | Purpose |
| --- | --- |
| `covered_search_dates` | Which calendar days Script 1 has already generated |
| `search_runs` | History of Script 1 generations |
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
