# Angular Jobs India

A small local web app that collects public Angular developer jobs in India, keeps them in SQLite, and filters them by posting date, search text, or required experience.

## Cloudflare version

The verified Workers + D1 implementation lives in [`cloudflare/`](cloudflare/README.md). The Python/SQLite version below is intentionally preserved as the fallback until the Cloudflare deployment is verified in your account.

## Run

Requires Python 3.10+ and no third-party packages.

```bash
python3 app.py
```

Open <http://127.0.0.1:8000>, then click **Refresh jobs**. The refresh reads multiple pages of LinkedIn's public guest job cards, Remote OK's public feed, and 19 public employer career boards. These include Postman, Thoughtworks, PhonePe, Groww, Slice, InMobi, HackerRank, Elastic, MongoDB, Rubrik, Stripe, Twilio, Samsara, Udemy, Cloudflare, Datadog, Okta, Mixpanel, and Amplitude. It does not log in or bypass access controls. Source markup and availability can change, and prior successful results remain in the local `jobs.db` if a refresh fails.

Search discovery covers Angular, Angular Developer, Angular Engineer, Frontend Engineer, Front-End Developer, UI Engineer, Full Stack Angular, TypeScript Angular, Java Angular, and .NET Angular. Broader titles are retained only when the listing explicitly mentions Angular, which expands coverage without filling the feed with unrelated frontend roles.

The free discovery crawler also reads seeded Lever and Ashby job boards. Additional public company career pages can be supplied through a comma-separated `CAREER_PAGE_SEEDS` environment variable; pages exposing Schema.org `JobPosting` JSON-LD are normalized and filtered without using a paid search API.

The dashboard source filter can isolate employer-crawler results, LinkedIn, Remote OK, or the optional Direct ATS index. Filtering never removes stored listings; it only changes which jobs are displayed.

The Cloudflare version optionally supports free Google sign-in. It links an existing account when Google returns the same verified email, or creates a Google-only account without storing Google tokens.

Experience is extracted only when the job description states a numeric requirement such as “3–5 years” or “4+ years.” Unknown requirements are clearly labelled instead of guessed.

## Enable broad direct-ATS search

Create a free Job Listings API key, then set it in the same Terminal session before starting the app:

```bash
export JLA_API_KEY="paste_your_key_here"
python3 app.py
```

The key remains in that Terminal session only. It is read by the server and is never sent to the browser or stored in the project.

## Accounts and application tracking

Create an account from the opening screen. Accounts, sessions, and application progress are stored locally in `jobs.db`; passwords are salted and hashed. Opening a job is recorded automatically, while **Mark as applied** confirms that an application was submitted. The tracker in the top navigation shows totals and recent activity.

## Test

```bash
python3 -m unittest discover -s tests -v
```

See `PROJECT.md` for the intentionally small scope and build tracker.
