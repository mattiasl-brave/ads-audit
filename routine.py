"""
Ad Performance Routine — entry point.

Usage:
    python routine.py --mode daily
    python routine.py --mode weekly
    python routine.py --mode weekly --client "Duroc Machine Tool"
    python routine.py --mode daily --dry-run
"""
import argparse
import csv
import json
import logging
import sys
import time
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import Optional

import config
from connectors import linkedin as li_connector
from connectors import middleware as mw
from connectors import ga4 as ga4_connector
from connectors import claude as claude_connector
from connectors import slack as slack_connector
from core import baseline as baseline_mod
from core import severity as sev_mod
from core import comparison as cmp_mod

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("routine")


# ── Date range helpers ────────────────────────────────────────────────────────

def get_date_ranges(mode: str, today: date) -> dict:
    yesterday = today - timedelta(days=1)
    if mode == "daily":
        return {
            "current_start": yesterday,
            "current_end": yesterday,
            "baseline_ref": today,
            "prior_start": today - timedelta(days=29),
            "prior_end": today - timedelta(days=2),
        }
    else:  # weekly
        current_start = today - timedelta(days=7)
        current_end = today - timedelta(days=1)
        prior_start = today - timedelta(days=14)
        prior_end = today - timedelta(days=8)
        yoy_start = today - timedelta(days=372)
        yoy_end = today - timedelta(days=366)
        return {
            "current_start": current_start,
            "current_end": current_end,
            "prior_start": prior_start,
            "prior_end": prior_end,
            "yoy_start": yoy_start,
            "yoy_end": yoy_end,
            "baseline_ref": today,
        }


# ── Per-platform fetch orchestration ──────────────────────────────────────────

def _fmt_value(kpi: str, val) -> str:
    if val is None:
        return "—"
    if kpi in ("ctr", "search_impression_share", "roas"):
        return f"{val:.2f}"
    if kpi in ("spend", "cpc", "cpm", "cpa"):
        return f"{val:,.0f}"
    if isinstance(val, float):
        return f"{val:,.0f}"
    return str(val)


def process_platform_metrics(
    client: dict,
    platform: str,
    kpis: list[str],
    current_data: dict,
    baseline: dict,
    prior_data: Optional[dict],
    yoy_data: Optional[dict],
    mode: str,
) -> tuple[list[dict], list[dict]]:
    """
    Returns (metric_rows, severity_items).
    metric_rows: one dict per KPI suitable for all_accounts.csv
    severity_items: filtered to CRITICAL/WATCH
    """
    client_type = client["client_type"]
    client_name = client["name"]

    # Filter KPIs for client type
    skip_kpis = set()
    if client_type == "lead_gen":
        skip_kpis = {"roas", "conversion_value"}

    comparisons = cmp_mod.build_comparisons(
        current_data, prior_data or {}, yoy_data
    ) if mode == "weekly" else {
        kpi: {"current": current_data.get(kpi), "prior": None, "wow_pct": None, "yoy_val": None, "yoy_pct": None}
        for kpi in kpis
    }

    metric_rows = []
    severity_items = []

    for kpi in kpis:
        if kpi in skip_kpis:
            continue
        current_val = current_data.get(kpi)
        if current_val is None:
            continue

        b_stats = baseline_mod.get_kpi_stats(baseline, kpi)
        sev = sev_mod.classify(
            kpi=kpi,
            current=float(current_val),
            baseline_mean=b_stats["mean"],
            baseline_std=b_stats["std"],
            baseline_count=b_stats["count"],
            client_type=client_type,
        )

        comp = comparisons.get(kpi, {})

        row = {
            "client": client_name,
            "client_type": client_type,
            "platform": platform,
            "kpi": kpi,
            "current_value": current_val,
            "baseline_mean": b_stats["mean"],
            "baseline_std": b_stats["std"],
            "sigma_deviation": sev.sigma,
            "wow_delta_pct": comp.get("wow_pct"),
            "yoy_delta_pct": comp.get("yoy_pct"),
            "severity": sev.severity,
        }
        metric_rows.append(row)

        if sev.severity in ("CRITICAL", "WATCH"):
            severity_items.append({
                "client": client_name,
                "platform": platform,
                "kpi": kpi,
                "severity": sev.severity,
                "current": current_val,
                "current_fmt": _fmt_value(kpi, current_val),
                "baseline_mean": b_stats["mean"],
                "baseline_fmt": _fmt_value(kpi, b_stats["mean"]),
                "sigma": sev.sigma,
                "direction": sev.direction,
                "override_reason": sev.override_reason,
            })

    return metric_rows, severity_items


# ── Google Ads per client ─────────────────────────────────────────────────────

def run_google_ads(client: dict, date_ranges: dict, mode: str) -> dict:
    customer_id = client.get("google_ads_customer_id")
    if not customer_id:
        return {}

    client_slug = client["name"].lower().replace(" ", "_")
    t0 = time.time()
    logger.info(f"[{client['name']}] Google Ads — fetching data")

    try:
        current = mw.fetch_google_ads_period(
            customer_id, date_ranges["current_start"], date_ranges["current_end"]
        ).get("data", {})

        # Build baseline
        def _daily_fn(start, end):
            return mw.fetch_google_ads_daily(customer_id, start, end)

        baseline = baseline_mod.build_baseline(
            client_slug, "google_ads", customer_id, _daily_fn, date_ranges["baseline_ref"]
        )

        prior = None
        yoy = None
        campaigns = []

        if mode == "weekly":
            prior = mw.fetch_google_ads_period(
                customer_id, date_ranges["prior_start"], date_ranges["prior_end"]
            ).get("data", {})
            yoy = mw.fetch_google_ads_period(
                customer_id, date_ranges["yoy_start"], date_ranges["yoy_end"]
            ).get("data", {})
            raw_campaigns = mw.fetch_google_ads_campaigns(
                customer_id, date_ranges["current_start"], date_ranges["current_end"]
            )
            campaigns = sorted(raw_campaigns, key=lambda x: x.get("spend", 0), reverse=True)[:5]

        metric_rows, severity_items = process_platform_metrics(
            client, "google_ads", mw.GOOGLE_ADS_KPIS,
            current, baseline, prior, yoy, mode
        )

        logger.info(f"[{client['name']}] Google Ads done in {time.time()-t0:.1f}s — {len(severity_items)} flags")
        return {
            "platform": "google_ads",
            "account_id": customer_id,
            "current": current,
            "prior": prior,
            "yoy": yoy,
            "baseline": baseline,
            "metric_rows": metric_rows,
            "severity_items": severity_items,
            "campaigns": campaigns,
            "error": None,
        }
    except Exception as e:
        logger.error(f"[{client['name']}] Google Ads failed: {e}")
        return {"platform": "google_ads", "error": str(e), "severity_items": [], "metric_rows": []}


# ── Meta Ads per client ───────────────────────────────────────────────────────

def run_meta_ads(client: dict, date_ranges: dict, mode: str) -> list[dict]:
    account_ids = client.get("meta_ad_account_ids") or []
    if not account_ids:
        return []

    client_slug = client["name"].lower().replace(" ", "_")
    results = []

    for account_id in account_ids:
        t0 = time.time()
        logger.info(f"[{client['name']}] Meta Ads ({account_id}) — fetching data")
        try:
            current = mw.fetch_meta_period(
                account_id, date_ranges["current_start"], date_ranges["current_end"]
            ).get("data", {})

            def _daily_fn(start, end, _aid=account_id):
                return mw.fetch_meta_daily(_aid, start, end)

            baseline = baseline_mod.build_baseline(
                client_slug, "meta_ads", account_id, _daily_fn, date_ranges["baseline_ref"]
            )

            prior = yoy = None
            campaigns = []

            if mode == "weekly":
                prior = mw.fetch_meta_period(
                    account_id, date_ranges["prior_start"], date_ranges["prior_end"]
                ).get("data", {})
                yoy = mw.fetch_meta_period(
                    account_id, date_ranges["yoy_start"], date_ranges["yoy_end"]
                ).get("data", {})
                raw_campaigns = mw.fetch_meta_campaigns(
                    account_id, date_ranges["current_start"], date_ranges["current_end"]
                )
                campaigns = sorted(raw_campaigns, key=lambda x: x.get("spend", 0), reverse=True)[:5]

            metric_rows, severity_items = process_platform_metrics(
                client, "meta_ads", mw.META_ADS_KPIS,
                current, baseline, prior, yoy, mode
            )

            logger.info(f"[{client['name']}] Meta Ads ({account_id}) done in {time.time()-t0:.1f}s")
            results.append({
                "platform": "meta_ads",
                "account_id": account_id,
                "current": current,
                "prior": prior,
                "yoy": yoy,
                "baseline": baseline,
                "metric_rows": metric_rows,
                "severity_items": severity_items,
                "campaigns": campaigns,
                "error": None,
            })
        except Exception as e:
            logger.error(f"[{client['name']}] Meta Ads ({account_id}) failed: {e}")
            results.append({
                "platform": "meta_ads",
                "account_id": account_id,
                "error": str(e),
                "severity_items": [],
                "metric_rows": [],
            })

    return results


# ── LinkedIn per client ───────────────────────────────────────────────────────

def run_linkedin(client: dict, date_ranges: dict, mode: str) -> dict:
    account_id = client.get("linkedin_ad_account_id")
    if not account_id:
        return {}

    client_slug = client["name"].lower().replace(" ", "_")
    t0 = time.time()
    logger.info(f"[{client['name']}] LinkedIn Ads — fetching data")

    try:
        current = li_connector.fetch_account_period(
            account_id, date_ranges["current_start"], date_ranges["current_end"]
        )

        def _daily_fn(start, end, _aid=account_id):
            return li_connector.fetch_daily_rows(_aid, start, end)

        baseline = baseline_mod.build_baseline(
            client_slug, "linkedin_ads", account_id, _daily_fn, date_ranges["baseline_ref"]
        )

        prior = yoy = None
        campaigns = []

        if mode == "weekly":
            prior = li_connector.fetch_account_period(
                account_id, date_ranges["prior_start"], date_ranges["prior_end"]
            )
            yoy = li_connector.fetch_account_period(
                account_id, date_ranges["yoy_start"], date_ranges["yoy_end"]
            )
            campaigns = li_connector.fetch_campaigns(
                account_id, date_ranges["current_start"], date_ranges["current_end"]
            )

        metric_rows, severity_items = process_platform_metrics(
            client, "linkedin_ads", li_connector.LINKEDIN_KPIS,
            current, baseline, prior, yoy, mode
        )

        logger.info(f"[{client['name']}] LinkedIn done in {time.time()-t0:.1f}s — {len(severity_items)} flags")
        return {
            "platform": "linkedin_ads",
            "account_id": account_id,
            "current": current,
            "prior": prior,
            "yoy": yoy,
            "baseline": baseline,
            "metric_rows": metric_rows,
            "severity_items": severity_items,
            "campaigns": campaigns,
            "error": None,
        }
    except Exception as e:
        logger.error(f"[{client['name']}] LinkedIn failed: {e}")
        return {"platform": "linkedin_ads", "error": str(e), "severity_items": [], "metric_rows": []}


# ── GA4 per client ────────────────────────────────────────────────────────────

def run_ga4(client: dict, date_ranges: dict) -> dict:
    prop_id = client.get("ga4_property_id")
    if not prop_id:
        return {}
    try:
        data = ga4_connector.fetch_conversions(
            prop_id, date_ranges["current_start"], date_ranges["current_end"]
        )
        logger.info(f"[{client['name']}] GA4 conversions: {data.get('conversions', '—')}")
        return data
    except Exception as e:
        logger.warning(f"[{client['name']}] GA4 failed (non-blocking): {e}")
        return {}


# ── Report writers ────────────────────────────────────────────────────────────

def _kpi_table_row(kpi: str, val, prior=None, yoy=None, wow_pct=None, yoy_pct=None, severity="OK") -> str:
    sev_icon = {"CRITICAL": "🔴", "WATCH": "🟡", "POSITIVE": "🟢", "OK": ""}.get(severity, "")
    current_str = _fmt_value(kpi, val)
    wow_str = cmp_mod.format_delta(wow_pct) if wow_pct is not None else "—"
    yoy_str = cmp_mod.format_delta(yoy_pct) if yoy_pct is not None else "—"
    return f"| {sev_icon} {kpi.replace('_', ' ').upper()} | {current_str} | {wow_str} | {yoy_str} |"


def write_client_report(
    client: dict,
    platform_results: list[dict],
    ga4_data: dict,
    date_ranges: dict,
    report_dir: Path,
    mode: str,
) -> Path:
    client_name = client["name"]
    client_type = client["client_type"]
    slug = client_name.lower().replace(" ", "_").replace("/", "-")
    out_path = report_dir / f"{slug}.md"

    active_platforms = [
        r["platform"] for r in platform_results if r.get("platform") and not r.get("error")
    ]

    lines = [
        f"# {client_name}",
        f"**Type:** {client_type.replace('_', ' ').title()}  |  "
        f"**Platforms:** {', '.join(p.replace('_', ' ').title() for p in active_platforms)}  |  "
        f"**Currency:** {client.get('currency', 'SEK')}",
        f"**Period:** {date_ranges['current_start']} – {date_ranges['current_end']}",
        "",
    ]

    for result in platform_results:
        platform = result.get("platform", "unknown")
        lines.append(f"## {platform.replace('_', ' ').title()}")

        if result.get("error"):
            lines.append(f"> **Error fetching data:** {result['error']}")
            lines.append("")
            continue

        current = result.get("current", {})
        prior = result.get("prior", {})
        yoy = result.get("yoy", {})

        # Build metrics table
        if mode == "weekly":
            lines.append("| KPI | Current | WoW | YoY |")
            lines.append("|-----|---------|-----|-----|")
        else:
            lines.append("| KPI | Value | vs Baseline |")
            lines.append("|-----|-------|-------------|")

        skip_kpis = {"roas", "conversion_value"} if client_type == "lead_gen" else set()

        for kpi, val in current.items():
            if kpi in skip_kpis or val is None:
                continue
            sev_row = next(
                (s for s in result.get("severity_items", []) if s["kpi"] == kpi),
                None
            )
            sev = sev_row["severity"] if sev_row else "OK"

            if mode == "weekly":
                comp = cmp_mod.build_comparisons(
                    {kpi: val},
                    {kpi: prior.get(kpi)} if prior else {},
                    {kpi: yoy.get(kpi)} if yoy else None,
                )
                c = comp.get(kpi, {})
                lines.append(_kpi_table_row(kpi, val, wow_pct=c.get("wow_pct"), yoy_pct=c.get("yoy_pct"), severity=sev))
            else:
                b_stats = baseline_mod.get_kpi_stats(result.get("baseline", {}), kpi)
                lines.append(_kpi_table_row(kpi, val, prior=b_stats.get("mean"), severity=sev))

        lines.append("")

        # Severity flags
        sev_items = result.get("severity_items", [])
        if sev_items:
            lines.append("**Flags:**")
            for s in sev_items:
                icon = "🔴" if s["severity"] == "CRITICAL" else "🟡"
                reason = f" — {s['override_reason']}" if s.get("override_reason") else ""
                sigma_str = f" ({s['sigma']:+.1f}σ)" if s.get("sigma") is not None else ""
                lines.append(
                    f"- {icon} {s['kpi'].upper().replace('_', ' ')}: "
                    f"{s['current_fmt']} vs baseline {s['baseline_fmt']}{sigma_str}{reason}"
                )
            lines.append("")

        # Top 5 campaigns (weekly only)
        campaigns = result.get("campaigns", [])
        if mode == "weekly" and campaigns:
            lines.append("**Top campaigns by spend:**")
            lines.append("| Campaign | Spend | CTR | CPA |")
            lines.append("|----------|-------|-----|-----|")
            for c in campaigns[:5]:
                lines.append(
                    f"| {c.get('campaign_name', c.get('campaign_id', 'Unknown'))} "
                    f"| {_fmt_value('spend', c.get('spend'))} "
                    f"| {_fmt_value('ctr', c.get('ctr'))} "
                    f"| {_fmt_value('cpa', c.get('cpa'))} |"
                )
            lines.append("")

        # Claude interpretation
        metrics_lines = []
        for kpi, val in current.items():
            if kpi in skip_kpis:
                continue
            metrics_lines.append(f"  {kpi}: {_fmt_value(kpi, val)}")

        sev_descs = [
            f"{s['severity']}: {s['kpi']} = {s['current_fmt']} (baseline {s['baseline_fmt']})"
            + (f" — {s['override_reason']}" if s.get("override_reason") else "")
            for s in sev_items
        ]

        interpretation = claude_connector.generate_interpretation(
            client_name=client_name,
            client_type=client_type,
            platform=platform.replace("_", " ").title(),
            metrics_summary="\n".join(metrics_lines),
            severity_items=sev_descs,
            mode=mode,
        )
        lines.append(f"**Analysis:** {interpretation}")
        lines.append("")

    # GA4 cross-reference
    if ga4_data:
        lines.append("## GA4 Cross-Reference")
        lines.append(f"Conversions: **{ga4_data.get('conversions', '—')}** "
                     f"| Sessions: {ga4_data.get('sessions', '—')} "
                     f"| Engaged: {ga4_data.get('engaged_sessions', '—')}")
        lines.append("")

    out_path.write_text("\n".join(lines))
    return out_path


def write_index(
    report_dir: Path,
    client_results: list[dict],
    mode: str,
    date_ranges: dict,
) -> tuple[Path, list[dict]]:
    all_severity: list[dict] = []
    for cr in client_results:
        for pr in cr.get("platform_results", []):
            for s in pr.get("severity_items", []):
                all_severity.append(s)

    all_severity.sort(key=lambda x: sev_mod.severity_rank(x["severity"]))
    critical = [s for s in all_severity if s["severity"] == "CRITICAL"]
    watch = [s for s in all_severity if s["severity"] == "WATCH"]

    n_clients = len(client_results)
    platform_names = sorted({
        pr["platform"]
        for cr in client_results
        for pr in cr.get("platform_results", [])
        if pr.get("platform") and not pr.get("error")
    })

    lines = [
        f"# Ad Performance Report — {mode.title()} — {date_ranges['current_start']}",
        "",
        f"**{n_clients} clients analyzed across {', '.join(p.replace('_',' ').title() for p in platform_names)}. "
        f"{len(critical)} critical findings, {len(watch)} watch items.**",
        "",
        "## Severity Summary",
        "",
        "| Client | Platform | KPI | Current | Baseline | σ | Severity |",
        "|--------|----------|-----|---------|----------|---|----------|",
    ]

    for s in all_severity:
        sigma_str = f"{s['sigma']:+.1f}" if s.get("sigma") is not None else "—"
        lines.append(
            f"| {s['client']} | {s['platform'].replace('_',' ').title()} "
            f"| {s['kpi'].upper().replace('_',' ')} "
            f"| {s['current_fmt']} "
            f"| {s['baseline_fmt']} "
            f"| {sigma_str} "
            f"| {s['severity']} |"
        )

    lines.append("")

    if critical:
        lines.append("## Critical Items (action required)")
        lines.append("")
        current_client = None
        for s in critical:
            if s["client"] != current_client:
                current_client = s["client"]
                lines.append(f"### {current_client}")
            direction = "↓" if s.get("direction") == "down" else "↑"
            reason = f" — {s['override_reason']}" if s.get("override_reason") else ""
            lines.append(
                f"- **{s['platform'].replace('_',' ').title()} / {s['kpi'].upper().replace('_',' ')}** "
                f"{direction} {s['current_fmt']} (baseline {s['baseline_fmt']}){reason}"
            )
        lines.append("")

    index_path = report_dir / "00_INDEX.md"
    index_path.write_text("\n".join(lines))
    return index_path, all_severity


def write_csv(report_dir: Path, client_results: list[dict]) -> Path:
    csv_path = report_dir / "all_accounts.csv"
    fieldnames = [
        "client", "client_type", "platform", "kpi", "current_value",
        "baseline_mean", "baseline_std", "sigma_deviation",
        "wow_delta_pct", "yoy_delta_pct", "severity",
    ]

    rows = []
    for cr in client_results:
        for pr in cr.get("platform_results", []):
            rows.extend(pr.get("metric_rows", []))

    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    return csv_path


# ── Main orchestration ────────────────────────────────────────────────────────

def run(mode: str, client_filter: Optional[str], dry_run: bool) -> None:
    today = date.today()
    date_ranges = get_date_ranges(mode, today)

    # Prepare report directory
    suffix = "_dry" if dry_run else ""
    report_dir = config.REPORTS_DIR / f"{today}_{mode}{suffix}"
    report_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"Starting {mode.upper()} run — {date_ranges['current_start']} to {date_ranges['current_end']}")
    if dry_run:
        logger.info("DRY RUN — Slack notifications suppressed")

    # Load clients
    clients = json.loads(config.CLIENTS_FILE.read_text())
    if client_filter:
        clients = [c for c in clients if c["name"].lower() == client_filter.lower()]
        if not clients:
            logger.error(f"No client found matching: {client_filter!r}")
            sys.exit(1)

    # LinkedIn token refresh (once, before any client processing)
    li_enabled = any(c.get("linkedin_ad_account_id") for c in clients)
    if li_enabled:
        logger.info("Refreshing LinkedIn access token...")
        try:
            li_connector.refresh_access_token()
        except li_connector.LinkedInAuthError as e:
            logger.error(str(e))
            sys.exit(1)

    client_results = []

    for client in clients:
        logger.info(f"{'─'*60}")
        logger.info(f"Processing: {client['name']} ({client['client_type']})")
        t_client = time.time()

        platform_results = []

        # Google Ads
        if client.get("google_ads_customer_id"):
            google_result = run_google_ads(client, date_ranges, mode)
            if google_result:
                platform_results.append(google_result)

        # Meta Ads
        if client.get("meta_ad_account_ids"):
            meta_results = run_meta_ads(client, date_ranges, mode)
            platform_results.extend(meta_results)

        # LinkedIn
        if client.get("linkedin_ad_account_id"):
            li_result = run_linkedin(client, date_ranges, mode)
            if li_result:
                platform_results.append(li_result)

        # GA4 (non-blocking cross-reference)
        ga4_data = run_ga4(client, date_ranges)

        # Write per-client report
        try:
            report_path = write_client_report(
                client, platform_results, ga4_data, date_ranges, report_dir, mode
            )
            logger.info(f"[{client['name']}] Report written: {report_path.name}")
        except Exception as e:
            logger.error(f"[{client['name']}] Report write failed: {e}")
            report_path = None

        client_results.append({
            "client": client,
            "platform_results": platform_results,
            "ga4_data": ga4_data,
            "report_path": report_path,
            "elapsed": time.time() - t_client,
        })
        logger.info(f"[{client['name']}] Done in {time.time()-t_client:.1f}s")

    # Write index + CSV
    index_path, all_severity = write_index(report_dir, client_results, mode, date_ranges)
    csv_path = write_csv(report_dir, client_results)

    critical_items = [s for s in all_severity if s["severity"] == "CRITICAL"]
    watch_items = [s for s in all_severity if s["severity"] == "WATCH"]

    logger.info(f"{'─'*60}")
    logger.info(f"Report directory: {report_dir}")
    logger.info(f"Critical: {len(critical_items)}  Watch: {len(watch_items)}")

    # Slack
    if not dry_run:
        if mode == "daily":
            msg = slack_connector.build_daily_message(
                len(clients), critical_items, str(report_dir)
            )
        else:
            msg = slack_connector.build_weekly_message(
                len(clients), len(critical_items), len(watch_items),
                critical_items[:5], str(report_dir)
            )
        slack_connector.post_message(msg)
    else:
        logger.info("[DRY RUN] Slack would send:")
        if mode == "daily":
            logger.info(slack_connector.build_daily_message(len(clients), critical_items, str(report_dir), dry_run=True))
        else:
            logger.info(slack_connector.build_weekly_message(len(clients), len(critical_items), len(watch_items), critical_items[:5], str(report_dir), dry_run=True))


def main():
    parser = argparse.ArgumentParser(description="Ad Performance Routine")
    parser.add_argument("--mode", choices=["daily", "weekly"], required=True)
    parser.add_argument("--client", type=str, default=None, help="Filter to a single client by name")
    parser.add_argument("--dry-run", action="store_true", help="Skip Slack; write to reports/*_dry/")
    args = parser.parse_args()
    run(args.mode, args.client, args.dry_run)


if __name__ == "__main__":
    main()
