"""
Validates API access for all clients (or a specified client) across all enabled platforms.
Run before first execution and whenever onboarding a new client.

Usage:
    python validate_clients.py
    python validate_clients.py --client "Duroc Machine Tool"
"""
import argparse
import json
import logging
import sys
from typing import Optional

import config
from connectors import linkedin as li_connector
from connectors import ga4 as ga4_connector
from connectors import middleware as mw

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("validate")

OK = "✓"
FAIL = "✗"
SKIP = "–"


def check_google_ads(customer_id: str) -> tuple[str, str]:
    if not config.MIDDLEWARE_BASE_URL:
        return FAIL, "MIDDLEWARE_BASE_URL not set"
    try:
        from datetime import date, timedelta
        yesterday = date.today() - timedelta(days=1)
        mw.fetch_google_ads_period(customer_id, yesterday, yesterday, granularity="account")
        return OK, "Access confirmed"
    except Exception as e:
        return FAIL, str(e)[:120]


def check_meta_ads(account_id: str) -> tuple[str, str]:
    if not config.MIDDLEWARE_BASE_URL:
        return FAIL, "MIDDLEWARE_BASE_URL not set"
    try:
        from datetime import date, timedelta
        yesterday = date.today() - timedelta(days=1)
        mw.fetch_meta_period(account_id, yesterday, yesterday, granularity="account")
        return OK, "Access confirmed"
    except Exception as e:
        return FAIL, str(e)[:120]


def check_linkedin(account_id: str) -> tuple[str, str]:
    if not config.LINKEDIN_CLIENT_ID:
        return FAIL, "LINKEDIN_CLIENT_ID not set"
    try:
        li_connector.refresh_access_token()
        ok, msg = li_connector.validate_access(account_id)
        return (OK if ok else FAIL), msg
    except li_connector.LinkedInAuthError as e:
        return FAIL, str(e)[:120]
    except Exception as e:
        return FAIL, str(e)[:120]


def check_ga4(property_id: str) -> tuple[str, str]:
    if not config.GOOGLE_APPLICATION_CREDENTIALS:
        return FAIL, "GOOGLE_APPLICATION_CREDENTIALS not set"
    try:
        ok, msg = ga4_connector.validate_access(property_id)
        return (OK if ok else FAIL), msg
    except Exception as e:
        return FAIL, str(e)[:120]


def validate_client(client: dict) -> dict:
    name = client["name"]
    results = {}

    customer_id = client.get("google_ads_customer_id")
    if customer_id:
        status, msg = check_google_ads(customer_id)
        results["google_ads"] = (status, msg, customer_id)
    else:
        results["google_ads"] = (SKIP, "Not configured", "—")

    meta_ids = client.get("meta_ad_account_ids") or []
    if meta_ids:
        statuses = []
        for mid in meta_ids:
            s, m = check_meta_ads(mid)
            statuses.append((s, m, mid))
        results["meta_ads"] = statuses
    else:
        results["meta_ads"] = [(SKIP, "Not configured", "—")]

    li_id = client.get("linkedin_ad_account_id")
    if li_id:
        status, msg = check_linkedin(li_id)
        results["linkedin_ads"] = (status, msg, li_id)
    else:
        results["linkedin_ads"] = (SKIP, "Not configured", "—")

    prop_id = client.get("ga4_property_id")
    if prop_id:
        status, msg = check_ga4(prop_id)
        results["ga4"] = (status, msg, prop_id)
    else:
        results["ga4"] = (SKIP, "Not configured", "—")

    return {"name": name, "results": results}


def print_report(validations: list[dict]) -> bool:
    any_fail = False
    for v in validations:
        print(f"\n{'='*60}")
        print(f"  {v['name']}")
        print(f"{'='*60}")
        for platform, result in v["results"].items():
            if isinstance(result, list):
                for (status, msg, account_id) in result:
                    flag = f"{status} {platform.upper().replace('_',' ')} ({account_id}): {msg}"
                    print(f"  {flag}")
                    if status == FAIL:
                        any_fail = True
            else:
                status, msg, account_id = result
                flag = f"{status} {platform.upper().replace('_',' ')} ({account_id}): {msg}"
                print(f"  {flag}")
                if status == FAIL:
                    any_fail = True
    return any_fail


def main():
    parser = argparse.ArgumentParser(description="Validate API access per client")
    parser.add_argument("--client", type=str, default=None)
    args = parser.parse_args()

    clients = json.loads(config.CLIENTS_FILE.read_text())
    if args.client:
        clients = [c for c in clients if c["name"].lower() == args.client.lower()]
        if not clients:
            logger.error(f"No client found: {args.client!r}")
            sys.exit(1)

    print(f"\nValidating {len(clients)} client(s)...\n")
    validations = [validate_client(c) for c in clients]
    has_failures = print_report(validations)

    print()
    if has_failures:
        print("⚠  Some checks failed — see above for details.")
        sys.exit(1)
    else:
        print("✓  All checks passed.")


if __name__ == "__main__":
    main()
