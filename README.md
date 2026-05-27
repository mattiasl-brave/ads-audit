# Ad Performance Routine

Automated daily exception monitor and weekly performance review for GoBrave clients across Google Ads, Meta Ads, and LinkedIn Ads.

## Modes

```bash
python routine.py --mode daily                       # Morning exception monitor
python routine.py --mode weekly                      # Monday full review
python routine.py --mode weekly --client "Duroc Machine Tool"  # Single client
python routine.py --mode daily --dry-run             # No Slack, writes to reports/*_dry/
```

## Setup

### 1. Install dependencies

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with real credentials
```

Required env vars:

| Variable | Description |
|---|---|
| `MIDDLEWARE_BASE_URL` | Cloud Run proxy URL (Google Ads + Meta) |
| `MIDDLEWARE_API_KEY` | Auth token for middleware |
| `LINKEDIN_CLIENT_ID` | LinkedIn app client ID |
| `LINKEDIN_CLIENT_SECRET` | LinkedIn app client secret |
| `LINKEDIN_REFRESH_TOKEN` | LinkedIn OAuth refresh token |
| `LINKEDIN_ACCESS_TOKEN` | LinkedIn OAuth access token (auto-refreshed) |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to GA4 service account JSON |
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `SLACK_BOT_TOKEN` | Slack bot token (xoxb-...) |

### 3. LinkedIn initial authentication

LinkedIn tokens expire. On first setup (and when the refresh token dies):

```bash
python refresh_linkedin_token.py
```

Follow the prompts — it opens an OAuth flow and writes tokens to `.env` automatically.

### 4. Validate access

```bash
python validate_clients.py
```

All platforms configured for each client will be tested. Fix any failures before running the routine.

---

## Onboarding a new client

1. Add an entry to `clients.json`:

```json
{
  "name": "Client Name",
  "client_type": "lead_gen",
  "ga4_property_id": "properties/XXXXXXXXX",
  "google_ads_customer_id": "XXX-XXX-XXXX",
  "meta_ad_account_ids": ["act_XXXXXXXXX"],
  "linkedin_ad_account_id": "urn:li:sponsoredAccount:XXXXXXXXX",
  "currency": "SEK"
}
```

Leave any field `null` or omit it to skip that platform for this client.

`client_type` must be either `"ecommerce"` or `"lead_gen"`:
- **ecommerce**: headline KPIs = ROAS, Conversion Value, CPA, Spend
- **lead_gen**: headline KPIs = Conversions (leads), CPA/CPL, Spend, CTR — ROAS and Conversion Value are hidden

2. Validate access:

```bash
python validate_clients.py --client "Client Name"
```

3. Test run (no Slack):

```bash
python routine.py --mode weekly --client "Client Name" --dry-run
```

4. Commit `clients.json`.

---

## Architecture

```
routine.py              Entry point — orchestrates per-client runs, writes reports, posts Slack
config.py               All env vars, paths, and threshold constants
clients.json            Client registry (committed, no secrets)

connectors/
  middleware.py         Calls Cloud Run proxy for Google Ads + Meta Ads
  linkedin.py           Direct LinkedIn Marketing API v2 (auto-refreshes token)
  ga4.py                GA4 Data API with service account
  claude.py             Anthropic API with system-prompt caching
  slack.py              Slack Web API

core/
  baseline.py           90-day rolling stats per account/KPI, cached to .baseline_cache/
  severity.py           σ-threshold classification + hard overrides
  comparison.py         WoW, YoY, prior-period delta calculations

validate_clients.py     Ping each platform per client — run before execution
refresh_linkedin_token.py  Interactive OAuth helper for LinkedIn re-auth
```

### Report output

Each run writes to `reports/YYYY-MM-DD_[mode]/`:

```
00_INDEX.md       Summary table + critical items (60-second read)
all_accounts.csv  One row per client × platform × KPI, sortable
ClientName.md     Per-client metrics + campaign table + Claude interpretation
```

### Severity logic

Thresholds are history-based, not static — so they scale correctly across accounts spending 500 SEK/day vs 50 000 SEK/day.

1. Pull 90-day daily baseline per account per KPI
2. Calculate mean ± standard deviation
3. Classify deviation:
   - **CRITICAL**: >2.5σ in the bad direction
   - **WATCH**: 1.5–2.5σ in the bad direction
   - **OK**: within 1.5σ

Hard overrides (fire regardless of σ):
- Spend = 0 when 28-day baseline > 100 SEK/day → CRITICAL
- Impressions = 0 when baseline > 0 → CRITICAL
- Conversions = 0 when baseline > 2/day → CRITICAL (likely tracking break)
- CTR < 30% of baseline mean → CRITICAL (tracking break or audience misfire)
- Search IS drop > 15pp absolute → CRITICAL

Baseline is cached locally in `.baseline_cache/` with a 6-hour TTL.

---

## Middleware API contract

The Cloud Run middleware is expected to expose:

```
GET /google-ads/accounts/{customer_id}/performance
    ?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&granularity=account|campaign|daily
    Authorization: Bearer {MIDDLEWARE_API_KEY}

GET /meta-ads/accounts/{account_id}/performance
    ?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&granularity=account|campaign|daily
    Authorization: Bearer {MIDDLEWARE_API_KEY}
```

Account response includes: `spend`, `impressions`, `clicks`, `ctr`, `cpc`,
`search_impression_share` (Google only), `conversions`, `conversion_value`, `cpa`, `roas`.

Meta also includes: `reach`, `frequency`, `cpm`.

Daily granularity returns `{"rows": [{"date": "YYYY-MM-DD", ...kpis...}]}`.

Campaign granularity returns `{"campaigns": [{...kpis, "campaign_id", "campaign_name"}]}`.

**If the middleware does not yet return `search_impression_share`, `conversion_value`, or daily granularity — flag that as middleware work. This routine will silently skip missing KPIs, but the baseline and σ calculations won't cover them.**

---

## Troubleshooting

**LinkedIn token expired**
```
LinkedInAuthError: LinkedIn token refresh failed (401)
```
Run `python refresh_linkedin_token.py` to re-authenticate.

**GA4 permission error**
Ensure the service account email has "Viewer" access on the GA4 property.

**Middleware returns 401/403**
Check `MIDDLEWARE_API_KEY` in `.env`.

**Baseline cache stale**
Delete `.baseline_cache/` to force a full re-fetch on next run.
```bash
rm -rf .baseline_cache/
```

**Zero baselines on new account**
If an account has fewer than 14 days of history, σ-thresholds are skipped and only hard overrides apply.
