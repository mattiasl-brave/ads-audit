"""
Period-over-period delta calculations.
"""
from typing import Optional


def pct_change(current: Optional[float], prior: Optional[float]) -> Optional[float]:
    """Returns % change (0.10 = +10%). None if either value missing or prior is zero."""
    if current is None or prior is None:
        return None
    if prior == 0:
        return None
    return (current - prior) / prior


def format_delta(delta: Optional[float], decimals: int = 1) -> str:
    if delta is None:
        return "—"
    sign = "+" if delta >= 0 else ""
    return f"{sign}{delta*100:.{decimals}f}%"


def aggregate_daily_rows(rows: list[dict], kpis: list[str]) -> dict:
    """
    Sums additive KPIs across rows; recalculates ratio KPIs from sums.
    rows: list of {date: str, kpi: value, ...}
    Returns a flat {kpi: total_or_ratio} dict.
    """
    totals: dict[str, float] = {k: 0.0 for k in kpis}
    count = 0
    for row in rows:
        count += 1
        for kpi in kpis:
            val = row.get(kpi)
            if val is not None:
                try:
                    totals[kpi] = totals.get(kpi, 0.0) + float(val)
                except (TypeError, ValueError):
                    pass

    # Recalculate ratios from aggregated counts
    result = dict(totals)
    impressions = totals.get("impressions", 0)
    clicks = totals.get("clicks", 0)
    spend = totals.get("spend", 0)
    conversions = totals.get("conversions", 0)
    conversion_value = totals.get("conversion_value", 0)
    reach = totals.get("reach", 0)

    if impressions > 0 and clicks >= 0:
        result["ctr"] = clicks / impressions
    if clicks > 0 and spend >= 0:
        result["cpc"] = spend / clicks
    if impressions > 0 and spend >= 0:
        result["cpm"] = spend / impressions * 1000
    if conversions > 0 and spend >= 0:
        result["cpa"] = spend / conversions
    if spend > 0 and conversion_value >= 0:
        result["roas"] = conversion_value / spend
    if reach > 0 and impressions >= 0:
        result["frequency"] = impressions / reach

    return result


def build_comparisons(current: dict, prior: dict, yoy: Optional[dict] = None) -> dict:
    """
    For each KPI in current, compute wow and yoy deltas.
    Returns {kpi: {current, prior, wow_pct, yoy_pct}}.
    """
    result = {}
    for kpi, current_val in current.items():
        prior_val = prior.get(kpi)
        yoy_val = yoy.get(kpi) if yoy else None
        result[kpi] = {
            "current": current_val,
            "prior": prior_val,
            "wow_pct": pct_change(current_val, prior_val),
            "yoy_val": yoy_val,
            "yoy_pct": pct_change(current_val, yoy_val),
        }
    return result
