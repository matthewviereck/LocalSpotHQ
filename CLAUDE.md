# LocalSpot - Automated Local Event Aggregator

## Project Overview
LocalSpot scrapes events from local venues (Colonial Theatre, Philly Expo Center), generates recurring events, and injects everything into a mobile-first HTML web app deployed to Hostinger.

## Tech Stack
- **Language**: Python 3
- **Dependencies**: `requests`, `beautifulsoup4` (install via `pip install -r requirements.txt`)
- **Frontend**: Static HTML + Tailwind CSS + vanilla JS (no framework)
- **Hosting**: Hostinger (shared hosting, PHP cron backup)

## Key Architecture
The project has two parallel implementations:
1. **Modular pipeline** (`pipeline/`, `scrapers/`, `config/`) - config-driven, supports multiple areas
2. **Root-level standalone scripts** - backward-compatible user-facing scripts

### Data Flow
```
Scrapers (scrapers/) → Raw JSON (data/*/scraped/)
Recurring events (pipeline/recurring.py) → recurring_events.json
  → merge (pipeline/merge.py) → all_events.json
  → transform (pipeline/transform.py) → events_formatted.json
  → inject into HTML template (pipeline/inject.py)
  → postprocess (pipeline/postprocess.py)
  → app.html (ready to deploy)
```

## Important Commands
```bash
# Install dependencies
pip install -r requirements.txt

# Run full pipeline (modular)
python pipeline/run.py --area phoenixville

# Run full pipeline (user-friendly wrapper)
python weekly_update.py

# Run individual steps
python scrapers/colonial_theatre.py
python scrapers/philly_expo.py
python pipeline/merge.py --area phoenixville
python pipeline/transform.py --area phoenixville
python pipeline/inject.py --area phoenixville
```

## Project Structure
- `config/` - Area configs (areas.json, phoenixville.json)
- `pipeline/` - Modular pipeline: run.py, recurring.py, merge.py, geo.py, transform.py, inject.py, postprocess.py, hub.py
- `scrapers/` - Web scrapers: colonial_theatre.py, philly_expo.py
- `templates/` - HTML template (app_template.html)
- `web/` - Static web files (index.html, robots.txt, sitemap.xml, submit.html)
- `data/phoenixville/` - Area data: dining.json, outings.json, plans.json, recurring config
- `deploy/` - PHP auto-update for Hostinger cron
- `archive/` - Historical phase completion docs

## Configuration
- `config/areas.json` - Registry of geographic areas (phoenixville and west_chester both enabled)
- `config/phoenixville.json` - Area-specific config (scrapers, data paths, deploy paths, metadata, town roster)
- `data/phoenixville/recurring_events_config.json` - Recurring event definitions

## Town rosters and geographic routing
Each area config carries a `towns` roster (name + lat/lng) and a `geo` block
(`radius_miles`, `tagline_towns`). `pipeline/geo.py` assigns every event to its
nearest roster town and drops anything outside the area — venue *names* are not
trusted, because discovery labels venues things like
"Eagleview Town Center, Exton (near Phoenixville)".

`run.py` pools all areas' `merge_sources` before routing, so an event one area's
discovery found still reaches the area whose roster actually claims it. The
header tagline is derived from the towns that have events, not hardcoded.
A town may set `dining_group` to share a neighbor's restaurant pool
(Mont Clare -> Phoenixville).

## Notes
- Scrapers use requests + BeautifulSoup with 30s timeouts. **Use
  `scrapers/http_headers.BROWSER_HEADERS`, not an ad-hoc `Mozilla/5.0`** — a
  bare UA gets a 403 from some venue hosts (this silently killed Uptown Knauer
  for five months).
- A failing scraper falls back to its last-good file rather than blanking the
  site, which also makes breakage invisible. `scripts/check_scraper_health.py`
  runs after deploy and fails the workflow when an active scraper has no
  upcoming events. Retire a dead scraper from the area config rather than
  leaving it to fail — the check is only honest if the config is.
- **Published calendars beat discovery** (2026-11-14): `scrapers/calendar_feeds.py`
  reads the calendars places already publish (iCal, Squarespace `?format=json`,
  the Elfsight calendar widget, FooEvents, and since 2026-11-16 Wix Events
  pages, which many small local sites use) - one `scrapers` entry per feed in
  the area config, settings under `options.feed`, output listed in
  `merge_sources`. Adding a venue that has one is a config entry, not code.
  Weekly programs are dropped with `max_repeats` (a storytime every Tuesday
  buries the weekend's one-offs). The 2026-11-14 survey of ~50 Phoenixville
  publishers is in the vault hub; government CivicPlus calendars turned out to
  be meetings only, and Valley Forge Tourism's list sits behind a session
  token, so neither is read.
- **Cross-source duplicates:** `merge.py` stamps each event with its source
  file (`_source`). `transform.fuzzy_dedupe` then also merges two copies from
  DIFFERENT files on the same day in the same town when their naming words
  agree ("Billy Gardell - Live Stand-Up Comedy at SoulJoel's" = "Comedian
  Billy Gardell returns to SoulJoel's"); one source is never merged with
  itself, and a festival run never with one night of it. Each merge is printed
  as "same event, two sources" in the build log, so check that list when you
  add a feed. When two copies tie on time, the place's own copy beats
  discovery's (`merge._is_direct`): discovery has listed a 7 PM show at 8 PM.
- Bandsintown is a dead source (403 bot wall for any plain HTTP client).
  `scrapers/molly_maguires.py` is retired for this reason; AI discovery covers
  that venue instead.
- Date parsing is custom regex-based (no dateutil dependency)
- HTML injection uses regex find/replace on `const eventsData = [...]` patterns
- **Design system (2026 redesign, branch `redesign-2026`):** all four page
  generators — the app template, `event_pages.py`, `guides.py` and `feeds.py` —
  link one hand-authored stylesheet, `assets/localspot.css`, which
  `postprocess.ship_design_css()` copies into every area's output. There is no
  Tailwind and no build step; edit the CSS directly. Before this, the app used
  Tailwind-CDN-compiled-to-`app.css` while each generated page carried its own
  ad-hoc inline CSS, so the site had four unrelated looks.
- The app's nav is Today / Events / News / Explore / Community. Dining was
  deliberately demoted out of the nav into a short reference inside "Explore".
- `data/<area>/town.json` holds civic info, schools and evergreen town facts;
  it is injected as `townData`. A missing file just renders those blocks empty.
- **The community board is emitted into the build** by `pipeline/community.py`,
  not uploaded by hand: the deploy rsyncs `output/<area>/` with `--delete`, so
  anything not written into the build is removed from the server. Posts are
  moderated — `community_moderate.php` needs `community_token.txt` one level
  ABOVE the docroot, and fails closed (503) when that file is absent.
- `deploy/auto_update.php` is a legacy server-side reimplementation. Since the
  2026-07-16 cutover it sees the `deploy/CUTOVER` marker and only sends the
  Friday digest — GitHub Actions owns the build and deploy. It has no town
  routing, so don't revive it without porting `pipeline/geo.py`.
- Events carry `time` and `price` when a source supplies them. Colonial, Oaks
  and Uptown publish neither (times live in AgileTicketing/OvationTix widgets),
  so those come from recurring config and discovery only.
- **A recurring event needs its season** (2026-12-28): a rolling rule in
  `recurring_events_config.json` runs all year unless it has
  `"active_months": [5, ..., 12]`. Read the organizer's page for the season
  before adding one; First Friday was listed for January to April for months.
- **"Today" is decided in the browser, in Eastern time** (`pipeline/livedates.py`),
  because the build runs hours after midnight. Never write "today", "tomorrow"
  or a count of today's events into a page at build time without a `data-day`
  the script can correct.
- `feeds.start_iso()` is the one place a listing's time becomes a structured
  start time; it leaves anything that isn't a plain clock time as a bare date.
- Root-level JSON files (all_events.json, etc.) are deprecated; pipeline uses `data/` subdirectories
- **Event URLs are pinned, not derived.** `pipeline/slugs.py` assigns each
  event's slug from the committed `data/<area>/slug_registry.json` (same
  venue + date + similar title = same URL, even after discovery re-titles it;
  same venue + year-stripped title = the annual repeat inherits the URL).
  New slugs drop standalone years. Every registered slug missing from a build
  gets a 301 (superseded), a stub page (ended < 90 days ago) or a 410 via the
  generated `output/<area>/.htaccess` - never a 404. The same `.htaccess`
  ends with a catch-all for slugs the registry never learned (pre-registry
  pages, events that moved areas): 301 to the same slug in another area if
  that page exists, else 410 served with `output/<area>/gone.html`. Copies
  of one listing at the same venue with the same year-stripped title within
  3 days share one page (a feed lists a multi-day event once per day, and
  the merge may keep a differently-titled copy for one day); when those
  titles map to several registered URLs the oldest wins and the rest 301.
  The workflow commits the registry back after each deploy; **never delete
  or hand-edit it**, and never compute a slug from a title anywhere else
  (the app reads `e.slug`).

## Promote button and the Thursday email (gate 1 of the network plan)

- **Promote this event** (`pipeline/promote.py`, `config/promote.json`,
  `web/promote_webhook.php`): every event page links to
  `/<area>/promote/?event=<slug>`; that page sends the buyer to the Stripe
  Payment Link with `client_reference_id=<area-slug>__<event-slug>`; Stripe
  calls `/promote_webhook.php`, which appends to `../promoted_log.json`
  (private) and rewrites `/promoted.json` (public: active pins). The app and
  the digest read `/promoted.json` at run time and filter by date themselves,
  because the file is only rewritten on the next purchase. **The build never
  knows who paid**, so a pin is live in seconds, not at 6:15 AM. While
  `payment_link` is empty the page ships with an interest form instead.
  Server-side needs, both one level above the docroot: `.stripe_webhook_secret`
  (webhook fails closed without it). `PROMOTE_DAYS` in the PHP must equal
  `days` in the config.
- **The Thursday email** (`deploy/send_digest.php`, run by
  `.github/workflows/thursday-digest.yml` over SSH): `crontab -l` is empty
  here, but an **hPanel cron does exist** (invisible to crontab, log in
  `~/.logs/cronjob_*`): it runs the legacy `auto_update.php` daily at 5 AM in
  digest-only mode and calls `sendWeeklyDigest()` on Fridays. It never
  delivered because `mail()` is dead (below). Actions is the clock now; the
  per-area ISO-week marker makes the Friday cron a no-op after Thursday's
  send, so leave it alone or delete it in hPanel, but never re-enable a
  second sender. The sender reads the deployed site's
  `eventsData`, routes subscribers by the `source` that `subscribe.php` stored
  (area name from the app, `event-page:<area-slug>` from event pages,
  `promote:<slug>` from the promote page; unmatched goes to Phoenixville), and
  is idempotent per area per ISO week. Dispatch it by hand with `dry_run` to
  render previews into `~/domains/localspothq.com/logs/` without sending, or
  `test_to` to send one copy to yourself.
- **PHP `mail()` on this Hostinger account delivers nothing** (2026-09-20: digest
  copies and a control message from a real mailbox all accepted, none arrived,
  `~/.logs/mail.log` is the only trace). All sending goes through
  `web/mailer.php` (authenticated SMTP, credentials in `../.smtp.json`, a real
  mailbox on the domain). Never add a bare `mail()` call.
- **The signup form was lost in the 2026-08 redesign**, which is why the list
  was empty on 2026-09-20. It now lives on the Today tab and on every event
  page (`SIGNUP_HTML` in `event_pages.py`). Keep it there: event pages are
  where organic search lands.

## The weekend case (Phoenixville)

- A small whodunit a week at `/phoenixville/weekend-case/` (the live case,
  then the archive) and `/phoenixville/weekend-case/case-<n>/` (every case,
  for good). `pipeline/cases.py` renders it from `data/phoenixville/cases.json`.
- **A case goes live on its `publish` date, a Thursday**, at the 6:15 AM
  build, ahead of the 7:50 AM Facebook post task. A case dated ahead is never
  written into the build, because its answer ships inside the page (base64,
  an anti-spoiler, not a secret; the repo is public anyway). Before the first
  date the index is a noindex teaser and nothing links to it.
- **New cases come from the Daily Dunnit generator**
  (`C:\Users\matth\Documents\Daily Dunnit`, setting `phoenixville`): it makes
  the grid and clues (one answer, no guessing, no clue that puts a named
  person at the answer's place) and writes `logic` next to each clue's text.
  A person writes the scene (about 150 words), teaser and reveal. Never edit
  a clue's text without its `logic`: `tests/test_case_pages.py` brute-forces
  every case in the file to exactly one answer and gates the build.
- **Setting rule:** real public places only (parks, trails, the Gay Street
  bridge, Lock 60), invented people, and no real business is ever the scene
  of a theft or mix-up. No dashes of any kind (compound hyphens included), no
  LLC or personal name in reader text.
- **Copy check before a case ships** (from the 10/29 blind playtest): each
  case stands alone, so anything a clue leans on is named in that case
  (Walt's notebook, Ruthie's coffee cart, Biscuit being Gus's beagle); dates
  read right on the Thursday it goes up ("last Saturday", never an event
  after the publish date); the reveal agrees with the scene; no two places
  that sound like one spot.
- **Counting solvers:** GA4 events `case_start`, `case_solve` (seconds,
  wrong) and `case_reveal`, all with `case_number`, sent only from the
  production hostname so local test plays never count. Signups from the case
  carry source `weekend-case:phoenixville` (routes to Phoenixville).

## Summer camp week planner (Phoenixville)

- `/phoenixville/camps/`, rendered by `pipeline/camps.py` from
  `data/phoenixville/camps.json`. Parents tick the weeks they want; picks stay
  in localStorage (no accounts, nothing about a child leaves the browser).
- **Hand checked data.** Every camp carries `source` (the page read) and
  `checked` (the date). `validate()` gates the build: Monday weeks, https
  links, no missing fields. Never add a fact without its source; the
  research sheet lives untracked in `camps/` in the main checkout.
- **Last season's weeks stand in until a camp posts.** `weeks_year: 2026`
  rows move to the 2027 grid at +364 days (Monday stays Monday) and draw
  dashed. Yearless dates that only fit the new season get
  `year_printed: false`; confirm them before calling them posted.
- **Camps with no dates online** (child care centers, waitlists) carry
  `weeks_year: null` and `weeks: []`; they render in their own section below
  the grid, answer the age, town and price filters, and drop out when a
  week is picked. Give them weeks only when the camp posts them.
- **Not in search until `"live": true`** in the data file: until then the
  page is noindex, left out of the sitemap and linked from nowhere, so a
  merge never publishes a half filled page. Going live is Matthew's call.
- **Clicks out are counted for the camps** (GA4 `camp_click` with `camp_id`),
  only when the data says live and on the production hostname. Picks are
  never sent anywhere, and the page says so; don't add a pick event without
  changing that line. Reporting by `camp_id` needs it registered as a custom
  dimension in GA4.
- **The planner logic is plain JS in `LOGIC_JS`** (restoring saved picks,
  totals, overlaps, minimum weeks, filters, local dates) and runs under Node
  in `tests/test_camp_pages.py`; keep DOM code out of it. Saved picks are ISO
  Mondays and are re-checked against the camp's weeks on every load, so a
  camp that changes its schedule can't leave a ghost week behind.
- **Build my summer** (`buildSummer` and `explain` in `LOGIC_JS`) fills the
  grid for a family in the browser: children's ages, weeks, day type,
  budget, towns or distance, siblings together, most weeks at one camp. Order
  of what counts: most child weeks filled, then weeks together (if asked),
  then fewest unpriced weeks, then cost. It is exact: each week's choices for
  all children, then a table over the weeks under the budget (or a small flow
  per child when there is a per camp limit); whole sessions and blocks of
  weeks are mended by splitting and solving again. The parent's own picks
  never move. It uses only camps with weeks on the grid and posted ages;
  optional `full_age_min` / `half_age_max` style fields give ages by day type.
  Every open week says why, naming a limit only when taking it away fills
  that week, and every change it offers is a solve it has already run.
  `tests/camp_build_check.py` is an independent checker (Python, no shared
  code) that every test plan goes through, with a small exact oracle; keep it
  independent. GA4 gets only `summer_build` with no parameters.

## Vault: log meaningful work without being asked

This repo's hub note is:

    C:\Users\matth\Documents\Second Brain MV\01 Projects\LocalSpotHQ\LocalSpotHQ.md

**Sessions in this repo do not load the vault's CLAUDE.md** - only this file -
so nothing else will remind you the vault exists. Treat updating the hub as
part of finishing a piece of work, not a separate task the user has to ask for.

**Log to "Notes & decisions"** (newest first, dated) when you:
- ship something users see, or deploy
- make a decision with a rationale worth not re-litigating
- find a bug whose *cause* would be expensive to rediscover
- discover a constraint about how the system actually behaves

**Tick or add "Next actions"** when work opens or closes one.

**Do NOT log** routine commits, refactors with no decision in them, or anything
the git log already answers. The hub is for *why*; the diff is the *what*. A hub
full of noise is as useless as an empty one.

**Also append one line to that day's note** in `05 Daily Notes/YYYY-MM-DD.md`
linking to `[[LocalSpotHQ]]`, so the day reads as a record of what happened.

Record the reusable lesson, not just the incident. "A path expression copied
between files at different directory depths is silently wrong" is worth keeping;
"fixed community.php" is not.
