"""
Cloud Run middleware connector for Google Ads and Meta Ads.

Expected middleware API contract (document here so middleware work is flagged early):

  GET {MIDDLEWARE_BASE_URL}/google-ads/accounts/{customer_id}/performance
      ?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&granularity=account|campaign
      Authorization: Bearer {MIDDLEWARE_API_KEY}

  Response (account granularity):
    {
      "customer_id": str,
      "start_date": str, "end_date": str,
      "data": {
        "spend": float, "impressions": int, "clicks": int,
        "ctr": float, "cpc": float, "search_impression_share": float,
        "conversions": float, "conversion_value": float, "cpa": float, "roas": float
      }
    }

  Response (campaign granularity):
    { ..., "campaigns": [ {"campaign_id": str, "campaign_name": str, "spend": float, ...} ] }

  GET {MIDDLEWARE_BASE_URL}/meta-ads/accounts/{account_id}/performance
      ?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&granularity=account|campaign
      Authorization: Bearer {MIDDLEWARE_API_KEY}

  Response (account granularity):
    {
      "account_id": str,
      "data": {
        "spend": float, "reach": int, "impressions": int, "frequency": float,
        "cpc": float, "cpm": float, "ctr": float,
        "conversions": float, "conversion_value": float, "cpa": float, "roas": float
      }
    }

  For daily baseline queries pass granularity=daily:
      Response: { "rows": [ {"date": "YYYY-MM-DD", "spend": float, ...} ] }

MISSING FIELDS: If the middleware does not yet return search_impression_share,
conversion_value, or daily granularity — flag that as middleware work before relying
on this routine for those metrics.
"""
import logging
from datetime import date
from typing import Optional

import requests

import config

logger = logging.getLogger(__name__)

SESSION = requests.Session()
SESSION.headers.update({"Authorization": f"Bearer {config.MIDDLEWARE_API_KEY}"})

TIMEOUT = 30


def _get(url: str, params: dict) -> dict:
    resp = SESSION.get(url, params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


# ── Google Ads ────────────────────────────────────────────────────────────────

GOOGLE_ADS_KPIS = [
    "spend", "impressions", "clicks", "ctr", "cpc",
    "search_impression_share", "conversions", "conversion_value", "cpa", "roas",
]


def fetch_google_ads_period(
    customer_id: str, start: date, end: date, granularity: str = "account"
) -> dict:
    url = f"{config.MIDDLEWARE_BASE_URL}/google-ads/accounts/{customer_id}/performance"
    data = _get(url, {
        "start_date": str(start),
        "end_date": str(end),
        "granularity": granularity,
    })
    return data


def fetch_google_ads_daily(customer_id: str, start: date, end: date) -> list[dict]:
    """Returns list of {date, spend, impressions, ...} dicts for baseline building."""
    url = f"{config.MIDDLEWARE_BASE_URL}/google-ads/accounts/{customer_id}/performance"
    data = _get(url, {
        "start_date": str(start),
        "end_date": str(end),
        "granularity": "daily",
    })
    return data.get("rows", [])


def fetch_google_ads_campaigns(customer_id: str, start: date, end: date) -> list[dict]:
    result = fetch_google_ads_period(customer_id, start, end, granularity="campaign")
    return result.get("campaigns", [])


# ── Meta Ads ──────────────────────────────────────────────────────────────────

META_ADS_KPIS = [
    "spend", "reach", "impressions", "frequency", "cpc", "cpm", "ctr",
    "conversions", "conversion_value", "cpa", "roas",
]


def fetch_meta_period(
    account_id: str, start: date, end: date, granularity: str = "account"
) -> dict:
    url = f"{config.MIDDLEWARE_BASE_URL}/meta-ads/accounts/{account_id}/performance"
    data = _get(url, {
        "start_date": str(start),
        "end_date": str(end),
        "granularity": granularity,
    })
    return data


def fetch_meta_daily(account_id: str, start: date, end: date) -> list[dict]:
    url = f"{config.MIDDLEWARE_BASE_URL}/meta-ads/accounts/{account_id}/performance"
    data = _get(url, {
        "start_date": str(start),
        "end_date": str(end),
        "granularity": "daily",
    })
    return data.get("rows", [])


def fetch_meta_campaigns(account_id: str, start: date, end: date) -> list[dict]:
    result = fetch_meta_period(account_id, start, end, granularity="campaign")
    return result.get("campaigns", [])
