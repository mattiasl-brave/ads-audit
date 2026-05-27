"""
Severity classification using σ-based thresholds + hard overrides.
Direction-aware: for each KPI we know whether 'up' or 'down' is bad.
"""
from dataclasses import dataclass
from typing import Optional

import config
from core.baseline import sigma_deviation

# direction: "down_bad" = drop is bad, "up_bad" = spike is bad, "both" = either direction
KPI_DIRECTION: dict[str, str] = {
    # Google Ads
    "spend":                     "both",
    "impressions":               "down_bad",
    "clicks":                    "down_bad",
    "ctr":                       "down_bad",
    "cpc":                       "up_bad",
    "search_impression_share":   "down_bad",
    "conversions":               "down_bad",
    "conversion_value":          "down_bad",
    "cpa":                       "up_bad",
    "roas":                      "down_bad",
    # Meta Ads
    "reach":                     "down_bad",
    "frequency":                 "up_bad",
    "cpm":                       "up_bad",
    # LinkedIn (same names reused where applicable)
}

# Hard-override conditions that fire regardless of σ (catch failure modes)
# Each entry: (kpi, condition_fn(current, baseline_mean), severity, label)
HARD_OVERRIDES = [
    ("spend",       lambda c, bm: c == 0 and bm is not None and bm > 100,     "CRITICAL", "Spend dropped to zero (budget exhausted or campaigns paused)"),
    ("impressions", lambda c, bm: c == 0 and bm is not None and bm > 0,       "CRITICAL", "Zero impressions (campaigns inactive or targeting error)"),
    ("conversions", lambda c, bm: c == 0 and bm is not None and bm > 2,       "CRITICAL", "Zero conversions (likely tracking break)"),
    ("ctr",         lambda c, bm: bm is not None and bm > 0 and c < 0.3 * bm, "CRITICAL", "CTR below 30% of baseline (tracking break or audience misfire)"),
]


@dataclass
class SeverityResult:
    severity: str           # CRITICAL | WATCH | OK | POSITIVE
    sigma: Optional[float]  # None if std=0 or insufficient history
    direction: str          # "down" | "up" | "neutral"
    override_reason: Optional[str]


def classify(
    kpi: str,
    current: float,
    baseline_mean: Optional[float],
    baseline_std: Optional[float],
    baseline_count: int = 0,
    client_type: str = "lead_gen",
) -> SeverityResult:
    """
    Returns a SeverityResult for (kpi, current) vs baseline stats.
    Hard overrides take precedence over σ-based thresholds.
    """
    # Ecommerce: ROAS/conversion_value going down is MORE critical
    # Lead gen: conversions/CPA are headline KPIs
    # (threshold values are symmetric for now; client_type can tune future rules)

    # --- Hard overrides ---
    for h_kpi, condition, sev, reason in HARD_OVERRIDES:
        if kpi == h_kpi and condition(current, baseline_mean):
            sigma = sigma_deviation(current, baseline_mean, baseline_std) if baseline_std else None
            direction = "down" if (current < baseline_mean if baseline_mean else True) else "up"
            return SeverityResult(sev, sigma, direction, reason)

    # --- Search Impression Share absolute drop override ---
    if kpi == "search_impression_share" and baseline_mean is not None:
        absolute_drop = baseline_mean - current
        if absolute_drop > 0.15:
            sigma = sigma_deviation(current, baseline_mean, baseline_std) if baseline_std else None
            return SeverityResult("CRITICAL", sigma, "down", f"Search IS dropped >{absolute_drop*100:.0f}pp absolute")

    if baseline_mean is None or baseline_count < config.MIN_BASELINE_DAYS_FOR_SIGMA:
        return SeverityResult("OK", None, "neutral", None)

    sigma = sigma_deviation(current, baseline_mean, baseline_std)
    if sigma is None:
        return SeverityResult("OK", None, "neutral", None)

    direction_rule = KPI_DIRECTION.get(kpi, "both")

    # Determine whether this deviation is in the "bad" direction
    is_down = sigma < 0
    is_up = sigma > 0
    bad_direction = (
        (direction_rule == "down_bad" and is_down)
        or (direction_rule == "up_bad" and is_up)
        or direction_rule == "both"
    )

    abs_sigma = abs(sigma)
    direction_label = "down" if is_down else "up"

    if bad_direction and abs_sigma >= config.SIGMA_CRITICAL:
        return SeverityResult("CRITICAL", sigma, direction_label, None)
    if bad_direction and abs_sigma >= config.SIGMA_WATCH:
        return SeverityResult("WATCH", sigma, direction_label, None)
    if not bad_direction and abs_sigma >= config.SIGMA_WATCH:
        return SeverityResult("POSITIVE", sigma, direction_label, None)

    return SeverityResult("OK", sigma, direction_label, None)


def severity_rank(severity: str) -> int:
    return {"CRITICAL": 0, "WATCH": 1, "POSITIVE": 2, "OK": 3}.get(severity, 4)
