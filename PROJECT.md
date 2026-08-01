# Angular Jobs India — Project Brief

## Goal

Build a small web app that collects public Angular developer job listings in India, shows the original application link, and lets users filter results by posting date and required experience.

## MVP scope

- Collect public job listings for the query **Angular Developer** in **India**.
- Store normalized listings in SQLite and remove duplicates.
- Show title, company, location, posting date, source, and original link.
- Filter by date range and search text.
- Filter by the candidate's years of experience when a listing states a requirement.
- Collect direct employer career-board listings alongside LinkedIn results.
- Allow a manual refresh and show the last scrape result.
- Keep the app useful when a source is temporarily unavailable by retaining earlier results.

## Deliberate non-goals

- User accounts, saved jobs, email alerts, or application tracking.
- Scraping sites that require login or bypassing anti-bot protections.
- A background job queue or production-scale crawler.
- AI ranking or resume matching.

## Technical choices

- Python standard library HTTP server (no framework dependency).
- SQLite for durable local storage.
- Server-rendered JSON API plus a small vanilla HTML/CSS/JS frontend.
- Source adapters isolated in `scrapers.py` so markup/API changes remain local.

## Data fields

`source`, `external_id`, `title`, `company`, `location`, `posted_at`, `url`, `description`, `experience_min`, `experience_max`, `scraped_at`

## Build tracker

- [x] Define the MVP and guardrails.
- [x] Implement database and deduplication.
- [x] Implement a public-source scraper.
- [x] Implement jobs/status/refresh APIs.
- [x] Build the date-filterable web UI.
- [x] Add tests and run instructions.
- [x] Verify the expanded live flow (64 listings returned in a clean run on 2026-07-31).
- [x] Add experience extraction, display, and filtering.
- [x] Add direct company ATS sources for less-visible jobs.
- [x] Fix source pagination and expose per-source result counts.
- [x] Add a public remote-job feed and expand direct employer coverage to 19 boards.
- [x] Add optional broad direct-ATS discovery through Job Listings API.
- [x] Add local user accounts and secure password hashing.
- [x] Add durable application tracking with automatic link-open capture.
- [x] Replace single-year filtering with a 1–4 year range that includes unspecified roles.
- [x] Redesign the product as a professional signed-in dashboard.
- [x] Expand discovery across related Angular/frontend search queries.
- [x] Add free Lever, Ashby, and structured career-page crawler adapters.
- [x] Add optional Google OpenID Connect sign-in for verified Google accounts.

## Product decisions

- “Date” means the source's published date, not the scrape date.
- Listings without a trustworthy published date remain visible under “Any time” only.
- Listings that do not explicitly state experience remain under “Any level” only; the app does not invent a requirement from the title.
- “Company careers” results come directly from public employer ATS boards.
- A refresh may partially succeed; successful sources are stored and unavailable sources are named in the status message.
- External application links open in a new tab.
- Refresh is intentionally user-triggered for the MVP; scheduled refresh can be added later.

## Next only if needed

- Add another source adapter after validating source quality.
- Add scheduled refresh for deployment.
- Add remote-friendly filters and saved searches.
