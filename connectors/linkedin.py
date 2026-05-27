"""
LinkedIn Marketing API connector — direct REST, no intermediary.
Uses three-legged OAuth with auto-refresh via refresh token.

Token lifecycle:
  - On each run, refresh_access_token() is called first.
  - New access token written back to .env via update_env_token().
  - If refresh fails (expired refresh token), raises LinkedInAuthError
    with instructions to re-authenticate.
"""
import logging
import os
import re
from datetime import date
from pathlib import Path
from typing import Optional

import requests

import config

logger = logging.getLogger(__name__)

API_BASE = "https://api.linkedin.com/v2"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
TIMEOUT = 30

LINKEDIN_KPIS = [
    "spend", "impressions", "clicks", "ctr", "cpc", "cpm", "conversions", "cpa", "frequency",
]


class LinkedInAuthError(Exception):
    pass


_access_token: Optional[str] = None


def _headers() -> dict:
    token = _access_token or config.LINKEDIN_ACCESS_TOKEN
    if not token:
        raise LinkedInAuthError("No LinkedIn access token available.")
    return {
        "Authorization": f"Bearer {token}",
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": "202302",
    }


def refresh_access_token() -> str:
    """
    Exchanges the refresh token for a new access token.
    Updates the module-level _access_token and patches .env in-place.
    Raises LinkedInAuthError with re-auth instructions on failure.
    """
    global _access_token

    refresh_token = config.LINKEDIN_REFRESH_TOKEN
    client_id = config.LINKEDIN_CLIENT_ID
    client_secret = config.LINKEDIN_CLIENT_SECRET

    if not all([refresh_token, client_id, client_secret]):
        raise LinkedInAuthError(
            "Missing LinkedIn credentials. Set LINKEDIN_CLIENT_ID, "
            "LINKEDIN_CLIENT_SECRET, and LINKEDIN_REFRESH_TOKEN in .env"
        )

    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=TIMEOUT,
    )

    if resp.status_code != 200:
        raise LinkedInAuthError(
            f"LinkedIn token refresh failed ({resp.status_code}): {resp.text}\n"
            "Run: python refresh_linkedin_token.py  — to re-authenticate interactively."
        )

    data = resp.json()
    new_token = data.get("access_token")
    if not new_token:
        raise LinkedInAuthError(f"No access_token in LinkedIn response: {data}")

    _access_token = new_token
    _patch_env_token(new_token)
    logger.info("LinkedIn access token refreshed successfully")
    return new_token


def _patch_env_token(token: str) -> None:
    env_path = Path(".env")
    if not env_path.exists():
        return
    text = env_path.read_text()
    if "LINKEDIN_ACCESS_TOKEN" in text:
        text = re.sub(r"^LINKEDIN_ACCESS_TOKEN=.*$", f"LINKEDIN_ACCESS_TOKEN={token}", text, flags=re.MULTILINE)
    else:
        text = text.rstrip("\n") + f"\nLINKEDIN_ACCESS_TOKEN={token}\n"
    env_path.write_text(text)


def _get(path: str, params: dict) -> dict:
    resp = requests.get(f"{API_BASE}/{path}", headers=_headers(), params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def _date_range_params(start: date, end: date) -> dict:
    return {
        "dateRange.start.day": start.day,
        "dateRange.start.month": start.month,
        "dateRange.start.year": start.year,
        "dateRange.end.day": end.day,
        "dateRange.end.month": end.month,
        "dateRange.end.year": end.year,
    }


def _parse_analytics_row(row: dict) -> dict:
    impressions = float(row.get("impressions", 0) or 0)
    clicks = float(row.get("clicks", 0) or 0)
    cost = float(row.get("costInLocalCurrency", 0) or 0)
    conversions = float((row.get("externalWebsiteConversions") or 0)) + float((row.get("oneClickLeads") or 0))

    result = {
        "spend": cost,
        "impressions": impressions,
        "clicks": clicks,
        "conversions": conversions,
        "ctr": clicks / impressions if impressions > 0 else 0,
        "cpc": cost / clicks if clicks > 0 else 0,
        "cpm": cost / impressions * 1000 if impressions > 0 else 0,
        "cpa": cost / conversions if conversions > 0 else 0,
    }

    # frequency requires uniqueMobileImpressions + uniqueDesktopImpressions
    unique = float((row.get("uniqueMobileImpressions") or 0)) + float((row.get("uniqueDesktopImpressions") or 0))
    if unique > 0:
        result["frequency"] = impressions / unique

    return result


ANALYTICS_FIELDS = (
    "impressions,clicks,costInLocalCurrency,"
    "externalWebsiteConversions,oneClickLeads,"
    "uniqueMobileImpressions,uniqueDesktopImpressions"
)


def fetch_account_period(account_id: str, start: date, end: date) -> dict:
    """Returns aggregated KPIs for the account over [start, end]."""
    params = {
        "q": "analytics",
        "pivot": "ACCOUNT",
        "timeGranularity": "ALL",
        "accounts": account_id,
        "fields": ANALYTICS_FIELDS,
        **_date_range_params(start, end),
    }
    data = _get("adAnalyticsV2", params)
    elements = data.get("elements", [])
    if not elements:
        return {k: 0.0 for k in ["spend", "impressions", "clicks", "conversions", "ctr", "cpc", "cpm", "cpa"]}
    return _parse_analytics_row(elements[0])


def fetch_daily_rows(account_id: str, start: date, end: date) -> list[dict]:
    """Returns list of {date, spend, impressions, ...} for baseline building."""
    params = {
        "q": "analytics",
        "pivot": "ACCOUNT",
        "timeGranularity": "DAILY",
        "accounts": account_id,
        "fields": f"dateRange,{ANALYTICS_FIELDS}",
        **_date_range_params(start, end),
    }
    data = _get("adAnalyticsV2", params)
    rows = []
    for elem in data.get("elements", []):
        dr = elem.get("dateRange", {})
        start_dr = dr.get("start", {})
        row_date = f"{start_dr.get('year')}-{start_dr.get('month', 1):02d}-{start_dr.get('day', 1):02d}"
        parsed = _parse_analytics_row(elem)
        parsed["date"] = row_date
        rows.append(parsed)
    return rows


def fetch_campaigns(account_id: str, start: date, end: date) -> list[dict]:
    """Returns top campaigns with aggregated KPIs."""
    # Fetch campaign list first
    camp_params = {
        "q": "search",
        "search.account.values[0]": account_id,
        "count": 50,
    }
    try:
        camp_data = _get("adCampaignsV2", camp_params)
    except Exception as e:
        logger.warning(f"LinkedIn campaigns fetch failed: {e}")
        return []

    campaign_urns = [c["id"] for c in camp_data.get("elements", [])]
    if not campaign_urns:
        return []

    params = {
        "q": "analytics",
        "pivot": "CAMPAIGN",
        "timeGranularity": "ALL",
        "accounts": account_id,
        "fields": f"pivotValues,{ANALYTICS_FIELDS}",
        **_date_range_params(start, end),
    }
    data = _get("adAnalyticsV2", params)

    campaigns = []
    for elem in data.get("elements", []):
        parsed = _parse_analytics_row(elem)
        pivot_vals = elem.get("pivotValues", [])
        parsed["campaign_id"] = pivot_vals[0] if pivot_vals else "unknown"
        parsed["campaign_name"] = parsed["campaign_id"]
        campaigns.append(parsed)

    return sorted(campaigns, key=lambda x: x.get("spend", 0), reverse=True)[:5]


def validate_access(account_id: str) -> tuple[bool, str]:
    try:
        params = {"q": "search", "search.account.values[0]": account_id, "count": 1}
        _get("adCampaignsV2", params)
        return True, "OK"
    except Exception as e:
        return False, str(e)
