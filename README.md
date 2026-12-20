# GradConnect SA — opportunity discovery backend

This repository contains the discovery pipeline for GradConnect SA. It searches for South African graduate programmes, internships and learnerships, then places possible opportunities in Supabase for human review.

**The collector never publishes automatically.** A search result is only a lead: the reviewer must confirm the official employer posting, eligibility, closing date and direct application link before setting a record to `published`.

## Project layout

- `src/pipeline.py` — rate-limited Firecrawl search, conservative candidate extraction and Supabase insertion.
- `supabase/setup.sql` — schema and permission setup for the existing opportunities table.
- `.github/workflows/collect-opportunities.yml` — twice-daily scheduled discovery and manual test run.
- `tests/test_pipeline.py` — local unit tests.
- `.env.example` — required environment variable names (no real secrets).

## GitHub Actions secrets

In the repository, open **Settings → Secrets and variables → Actions → New repository secret**. Add these three secrets exactly:

| Secret name | Value |
|---|---|
| `FIRECRAWL_API_KEY` | Your Firecrawl API key beginning with `fc-` |
| `SUPABASE_URL` | The project URL, for example `https://PROJECTREF.supabase.co` |
| `SUPABASE_SECRET_KEY` | Supabase secret key beginning with `sb_secret_` |

Do not paste credentials into source files, commits or README files. The Supabase secret key has privileged backend access and must stay in GitHub Secrets only.

**An OpenAI API key is no longer required by this workflow.** The collector uses search-result titles, URLs and short snippets to create review candidates. It deliberately does not guess missing details or populate the application URL.

The pipeline accepts a `SUPABASE_URL` that accidentally ends in `/rest/v1/`, but the preferred value is the base project URL without that suffix.

## Schedule and limits

The workflow targets 08:00 and 16:00 South African time:
- 06:00 UTC
- 14:00 UTC

Each run performs up to six searches, returns up to four results per search and queues at most twenty candidates. Queries rotate between runs to cover finance, technology, engineering, mining, agriculture, energy, supply chain, law, health, education, business, public-sector and other industries.

Requests to Firecrawl are spaced out to respect the account's rate limit. If Firecrawl still returns a 429 response, the collector reads its retry delay and tries once more. GitHub Actions may delay scheduled runs during busy periods; use the manual run for a test.

## First manual test

After the three secrets are saved:

1. Open the repository's **Actions** tab.
2. Select **GradConnect SA opportunity collection**.
3. Click **Run workflow**.
4. Open the run and check the logs for the discovery summary.
5. In Supabase Table Editor, filter `opportunities` to `status = pending_review`.

## Review and approval

For each candidate, open the source page and verify the employer, South African eligibility, programme type, qualifications, location, closing date and direct employer application link.

Only after these checks should you:
- Set `application_url` to the employer's real application page.
- Fill any confirmed details such as `closing_date`, `eligibility` and study fields.
- Set `status = 'published'`.

Set unsuitable candidates to `rejected`. The public website displays only records where `status = 'published'` and `is_active = true`.

Repeat discoveries only refresh `last_verified_at`; they do not overwrite reviewed details or reset a published record to pending review. Past-deadline records are marked expired and inactive.

## Coverage and limitations

This is broad web discovery, not a guarantee that every vacancy will be found. Search snippets can be incomplete or stale. The system therefore leaves fields unknown until a human verifies the original source.

Prefer official employer career pages. Third-party job boards can be discovery leads, but do not publish them as the application destination. Facebook, LinkedIn and Glassdoor search results are skipped because the previous collector could not retrieve those sites reliably.

Respect site terms, robots policies, rate limits and access controls. Do not bypass logins, paywalls or CAPTCHAs.
