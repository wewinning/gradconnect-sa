# GradConnect SA — opportunity collection backend

This repository contains the first backend collector for GradConnect SA. It searches for South African graduate programmes, internships and learnerships, extracts structured details, and queues new records for human approval.

**The collector never publishes opportunities automatically.**

## Project layout

- `src/pipeline.py` — Firecrawl search/scraping, OpenAI extraction and Supabase insertion.
- `supabase/setup.sql` — schema and permission setup for the existing opportunities table.
- `.github/workflows/collect-opportunities.yml` — twice-daily scheduled collection and manual test run.
- `tests/test_pipeline.py` — local unit tests.
- `.env.example` — required environment variable names (no real secrets).

## One-time Supabase setup

The `opportunities` table already exists in the project. Run `supabase/setup.sql` once in the Supabase SQL Editor to ensure the collector columns, public read-only permissions and approval policy are configured.

## Add GitHub Actions secrets

In this private repository, open **Settings → Secrets and variables → Actions → New repository secret**. Add these four secrets exactly:

| Secret name | Value |
|---|---|
| `FIRECRAWL_API_KEY` | Firecrawl key beginning with `fc-` |
| `OPENAI_API_KEY` | OpenAI Platform API key |
| `SUPABASE_URL` | Supabase Project URL |
| `SUPABASE_SECRET_KEY` | Supabase secret key beginning with `sb_secret_` |

Do not paste these credentials into source files, commits, README files or ChatGPT. The Supabase secret key has privileged backend access and must stay in GitHub Secrets only.

The workflow selects `gpt-6.2-sol` as the extraction model. Model is configurable through `OPENAI_MODEL`.

## First manual test

After the four secrets are saved:
1. Open the **Actions** tab.
2. Select **GradConnect SA opportunity collection**.
3. Click **Run workflow**.
4. Inspect the run logs.
5. In Supabase Table Editor, filter `opportunities` to `status = pending_review`.

The first workflow is limited to 20 pages to keep initial usage modest.

## Schedule

The workflow targets 08:00 and 16:00 South African time:
- 06:00 UTC
- 14:00 UTC

GitHub Actions may delay scheduled runs during busy periods. These are target times, not guaranteed exact execution times. Use the manual run for the first test.

## Approval process

For every pending candidate, open its source page and verify the employer, South African eligibility, programme type, qualifications, location, closing date and real application link. Only then set `status = 'published'`. Reject false positives by setting `status = 'rejected'`.

The public website must display only records where `status = 'published'` and `is_active = true`.

The collector does not overwrite manually reviewed fields or reset a previously approved record to pending review on repeat scans.

## Coverage and limits

Search queries cover finance, banking, technology, engineering, mining, agriculture, energy, manufacturing, supply chain, law, health, education, business, marketing, HR, environmental work, development and public-sector opportunities. This is broad discovery coverage, not a guarantee that every vacancy will be found.

Prefer official employer career pages. Third-party job boards can be discovery leads, but human reviewers should verify the vacancy and application route before approval. Respect each site's terms, robots policies, rate limits and access controls. Do not bypass logins, paywalls or CAPTCHAs.

## Current deployment status

This repository contains source code only. Collection starts after the Supabase SQL setup is confirmed, four GitHub secrets are added, and the first manual Actions run succeeds.
