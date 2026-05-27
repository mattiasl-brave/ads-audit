"""
GA4 connector — direct via google-analytics-data with service account.
Pulls conversion counts per date range as a cross-reference data point.
"""
import logging
from datetime import date
from typing import Optional

from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    DateRange,
    Metric,
    RunReportRequest,
)

import config

logger = logging.getLogger(__name__)

_client: Optional[BetaAnalyticsDataClient] = None


def _get_client() -> BetaAnalyticsDataClient:
    global _client
    if _client is None:
        _client = BetaAnalyticsDataClient()
    return _client


def fetch_conversions(property_id: str, start: date, end: date) -> dict:
    """
    Returns {conversions: float, sessions: float, engaged_sessions: float}
    for the given property and date range.
    """
    client = _get_client()

    request = RunReportRequest(
        property=property_id,
        date_ranges=[DateRange(start_date=str(start), end_date=str(end))],
        metrics=[
            Metric(name="conversions"),
            Metric(name="sessions"),
            Metric(name="engagedSessions"),
        ],
    )

    try:
        response = client.run_report(request)
    except Exception as e:
        logger.error(f"GA4 fetch failed for {property_id}: {e}")
        return {}

    if not response.rows:
        return {"conversions": 0.0, "sessions": 0.0, "engaged_sessions": 0.0}

    row = response.rows[0]
    values = [float(v.value or 0) for v in row.metric_values]
    return {
        "conversions": values[0] if len(values) > 0 else 0.0,
        "sessions": values[1] if len(values) > 1 else 0.0,
        "engaged_sessions": values[2] if len(values) > 2 else 0.0,
    }


def validate_access(property_id: str) -> tuple[bool, str]:
    try:
        fetch_conversions(
            property_id,
            date.today().replace(day=1),
            date.today(),
        )
        return True, "OK"
    except Exception as e:
        return False, str(e)
