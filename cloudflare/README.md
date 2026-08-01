# Angle on Cloudflare Workers + D1

This is the Cloudflare implementation of the existing Python app. The original `app.py`, `db.py`, `scrapers.py`, `static/`, and `jobs.db` remain in place and continue to run independently.

## What moved

- The HTTP API and scheduled refresh run in an ES-module Worker.
- D1 stores jobs, accounts, sessions, scrape runs, and application tracking.
- Workers Static Assets serves the unchanged frontend from `../static`.
- A Cron Trigger refreshes sources every six hours; the signed-in manual refresh still works.
- Passwords use PBKDF2-SHA256 at Cloudflare Web Crypto's supported 100,000-iteration limit. Imported Python users retain their history but require a one-time password rehash before signing in.
- LinkedIn and the optional direct-ATS index search ten related Angular/frontend role names, then apply a shared Angular engineering relevance filter before storing results.
- Free crawler adapters read seeded Lever and Ashby boards and optionally extract Schema.org `JobPosting` data from operator-configured public career pages.
- Optional Google OpenID Connect sign-in uses Authorization Code flow with state and PKCE, then links verified Google emails to existing accounts.

## Verified locally

```bash
cd cloudflare
npm install
npm test
npm run check
npm run db:migrate:local
npm run dev
```

Open <http://localhost:8787>. A local scheduled refresh can be triggered with:

```bash
curl http://localhost:8787/cdn-cgi/handler/scheduled
```

## Deploy without removing Python

Keep the Python app running until the final verification step succeeds.

1. Authenticate Wrangler and create D1:

   ```bash
   cd cloudflare
   npx wrangler login
   npx wrangler d1 create angle-jobs
   ```

2. Copy the returned `database_id` into `wrangler.jsonc`, replacing `REPLACE_WITH_D1_DATABASE_ID`.

3. Create the remote schema:

   ```bash
   npm run db:migrate:remote
   ```

4. Optional: import the current SQLite jobs, users, application history, and completed scrape history. Sessions are intentionally omitted. Python's 310,000-iteration password hashes exceed Cloudflare Web Crypto's 100,000-iteration limit, so imported users require a one-time password rehash before signing in.

   ```bash
   python3 tools/export_sqlite.py ../jobs.db > /tmp/angle-d1-import.sql
   npx wrangler d1 execute angle-jobs --remote --file /tmp/angle-d1-import.sql
   ```

5. Optional: configure the direct-ATS integration. This stores the key as a Worker secret, not in source control.

   ```bash
   npx wrangler secret put JLA_API_KEY
   ```

6. Deploy:

   ```bash
   npm run deploy
   ```

7. Open the printed `workers.dev` URL and verify this checklist before directing users to it:

   - The login screen and styles load.
   - An imported account can sign in, or a new account can register.
   - Jobs load and search/date/experience filters work.
   - **Mark as applied** updates the tracker.
   - **Refresh feed** starts and `/api/status` eventually reports `complete`.
   - The next scheduled run appears in `scrape_runs` (the configured Cron uses UTC).

Only after all checks pass should you switch a custom domain or retire the Python process. Keeping the Python files and `jobs.db` provides a straightforward fallback; a Worker deployment can also be rolled back from Wrangler/Cloudflare deployment history.

## Configuration notes

- Static files run asset-first, while `/api/*` is routed to the Worker first.
- The partial unique index on `scrape_runs` prevents overlapping refreshes across Worker isolates.
- D1 writes are batched below the per-call statement limit.
- A refresh retains old jobs if one or more upstream sources fail.

### Add public career-page seeds

For local development, add a comma-separated list of HTTPS career pages to `.dev.vars`:

```text
CAREER_PAGE_SEEDS="https://company.example/careers,https://another.example/jobs"
```

For production, add a non-secret `vars.CAREER_PAGE_SEEDS` value in `wrangler.jsonc`, or configure the variable in the Cloudflare dashboard. Only the first 20 HTTPS seeds are fetched. Pages must expose Schema.org `JobPosting` JSON-LD; ATS-hosted boards should be added to the appropriate seeded board map instead.

### Enable Google sign-in

Create a Google OAuth 2.0 **Web application** client with this exact authorized redirect URI:

```text
https://angle-jobs.rohit-jobs.workers.dev/api/auth/google/callback
```

Then configure the client credentials without committing them:

```bash
npx wrangler secret put GOOGLE_CLIENT_ID
npx wrangler secret put GOOGLE_CLIENT_SECRET
```

Apply migration `0002_google_sign_in.sql` before deploying. The Google button stays hidden until both values are configured. Only `openid email profile` scopes are requested; Google access and refresh tokens are not stored.
