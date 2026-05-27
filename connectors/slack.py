"""
Slack connector — posts to #claude (C0ATR6KHT7B).
"""
import logging

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

import config

logger = logging.getLogger(__name__)

_client = None


def _get_client() -> WebClient:
    global _client
    if _client is None:
        _client = WebClient(token=config.SLACK_BOT_TOKEN)
    return _client


def post_message(text: str, blocks: list = None) -> bool:
    try:
        kwargs = {
            "channel": config.SLACK_CHANNEL_ID,
            "text": text,
        }
        if blocks:
            kwargs["blocks"] = blocks
        _get_client().chat_postMessage(**kwargs)
        logger.info(f"Slack message sent to {config.SLACK_CHANNEL_ID}")
        return True
    except SlackApiError as e:
        logger.error(f"Slack error: {e.response['error']}")
        return False
    except Exception as e:
        logger.error(f"Slack send failed: {e}")
        return False


def build_daily_message(
    n_clients: int,
    critical_items: list[dict],
    report_dir: str,
    dry_run: bool = False,
) -> str:
    prefix = "[DRY RUN] " if dry_run else ""
    if not critical_items:
        return f"{prefix}Daily ads check complete — inget kritiskt idag. ({n_clients} clients analyzed)"

    lines = [f"{prefix}Daily ads alert — {len(critical_items)} critical item(s) across {n_clients} clients:\n"]
    for item in critical_items[:10]:
        direction = "↓" if item.get("direction") == "down" else "↑"
        lines.append(
            f"• {item['client']} / {item['platform']} — "
            f"{item['kpi'].upper().replace('_', ' ')} {direction} "
            f"({item.get('current_fmt', '')} vs baseline {item.get('baseline_fmt', '')})"
        )
    if len(critical_items) > 10:
        lines.append(f"  ...and {len(critical_items) - 10} more")
    lines.append(f"\nReport: {report_dir}")
    return "\n".join(lines)


def build_weekly_message(
    n_clients: int,
    n_critical: int,
    n_watch: int,
    top_items: list[dict],
    report_dir: str,
    dry_run: bool = False,
) -> str:
    prefix = "[DRY RUN] " if dry_run else ""
    lines = [
        f"{prefix}Weekly ads review — {n_clients} clients | {n_critical} critical, {n_watch} watch items\n"
    ]
    if top_items:
        lines.append("Top findings:")
        for item in top_items[:5]:
            direction = "↓" if item.get("direction") == "down" else "↑"
            lines.append(
                f"• {item['client']} / {item['platform']} — "
                f"{item['kpi'].upper().replace('_', ' ')} {direction}"
            )
    lines.append(f"\nReport: {report_dir}")
    return "\n".join(lines)
