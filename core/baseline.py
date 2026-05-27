"""
90-day rolling baseline per client/platform/account/KPI.
Results are cached to .baseline_cache/ with a TTL to avoid re-fetching on every run.
"""
import json
import logging
import math
import re
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import config

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = config.BASELINE_CACHE_TTL_HOURS * 3600


def _cache_path(client_slug: str, platform: str, account_id: str) -> Path:
    safe_account = re.sub(r"[^a-zA-Z0-9_-]", "_", str(account_id))
    path = config.BASELINE_CACHE_DIR / client_slug / platform / f"{safe_account}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_cache(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        if time.time() - data.get("cached_at", 0) > CACHE_TTL_SECONDS:
            return None
        return data
    except Exception:
        return None


def _save_cache(path: Path, data: dict) -> None:
    data["cached_at"] = time.time()
    path.write_text(json.dumps(data, default=str))


def compute_stats(values: list[float]) -> dict:
    """Returns mean, std, count for a list of numeric values."""
    valid = [v for v in values if v is not None and not math.isnan(v)]
    n = len(valid)
    if n == 0:
        return {"mean": None, "std": None, "count": 0}
    mean = sum(valid) / n
    if n == 1:
        return {"mean": mean, "std": 0.0, "count": 1}
    variance = sum((x - mean) ** 2 for x in valid) / (n - 1)
    return {"mean": mean, "std": math.sqrt(variance), "count": n}


def sigma_deviation(current: float, mean: float, std: float) -> Optional[float]:
    if std is None or std == 0:
        return None
    return (current - mean) / std


def build_baseline(
    client_slug: str,
    platform: str,
    account_id: str,
    fetch_fn,  # callable(start_date, end_date) -> dict[kpi -> float]
    reference_date: date,
) -> dict:
    """
    Returns cached or freshly computed 90-day baseline stats per KPI.
    fetch_fn must return a dict mapping KPI names to daily totals for the requested range.
    The baseline excludes the reference_date itself (yesterday for daily mode).
    """
    cache_path = _cache_path(client_slug, platform, account_id)
    cached = _load_cache(cache_path)
    if cached:
        logger.debug(f"[{client_slug}/{platform}/{account_id}] Using cached baseline")
        return cached

    end = reference_date - timedelta(days=1)
    start = reference_date - timedelta(days=config.BASELINE_DAYS)

    logger.info(f"[{client_slug}/{platform}/{account_id}] Fetching {config.BASELINE_DAYS}-day baseline ({start} – {end})")
    t0 = time.time()

    # fetch_fn returns daily rows: list of {date: str, kpi: value, ...}
    daily_rows = fetch_fn(start, end)

    # Pivot to per-KPI lists
    kpi_series: dict[str, list[float]] = {}
    for row in daily_rows:
        for kpi, val in row.items():
            if kpi == "date":
                continue
            if kpi not in kpi_series:
                kpi_series[kpi] = []
            if val is not None:
                try:
                    kpi_series[kpi].append(float(val))
                except (TypeError, ValueError):
                    pass

    stats = {kpi: compute_stats(vals) for kpi, vals in kpi_series.items()}
    result = {
        "account_id": str(account_id),
        "platform": platform,
        "baseline_start": str(start),
        "baseline_end": str(end),
        "days_fetched": len(daily_rows),
        "stats": stats,
    }

    _save_cache(cache_path, result)
    logger.info(
        f"[{client_slug}/{platform}/{account_id}] Baseline built in {time.time()-t0:.1f}s "
        f"({len(daily_rows)} days, {len(stats)} KPIs)"
    )
    return result


def get_kpi_stats(baseline: dict, kpi: str) -> dict:
    """Returns {mean, std, count} for a KPI from a baseline dict, or all-None if missing."""
    return baseline.get("stats", {}).get(kpi, {"mean": None, "std": None, "count": 0})
