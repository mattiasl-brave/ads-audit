"""
Claude API connector — generates per-platform interpretations.
System prompt is cached via Anthropic prompt caching to reduce cost on repeated runs.
"""
import logging
from typing import Optional

import anthropic

import config

logger = logging.getLogger(__name__)

_client: Optional[anthropic.Anthropic] = None

SYSTEM_PROMPT = """You are a senior performance marketing analyst at a Swedish digital agency called GoBrave.
You specialize in interpreting paid media data (Google Ads, Meta Ads, LinkedIn Ads) for B2B and ecommerce clients.

Your role:
- Write concise, actionable 2-4 sentence interpretations of ad performance data.
- Focus on what is notably different, likely causes, and what to investigate first.
- Distinguish between ecommerce clients (headline: ROAS, Conversion Value, CPA) and lead gen clients (headline: Conversions/Leads, CPL/CPA, CTR).
- Never mention ROAS or Conversion Value for lead gen clients.
- Flag data quality issues clearly (zero conversions, zero impressions = likely tracking problems, not just bad performance).
- Be direct. Skip filler phrases like "It's worth noting that..." or "Overall...".
- Write in professional English unless the data or context is clearly Swedish, in which case metric names in output stay in English.
- If severity is all OK, confirm that clearly in one sentence.

Output format: plain prose, 2-4 sentences maximum. No bullet points. No headers."""


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def generate_interpretation(
    client_name: str,
    client_type: str,
    platform: str,
    metrics_summary: str,
    severity_items: list[str],
    mode: str = "daily",
) -> str:
    """
    Returns a 2-4 sentence interpretation of the platform data.
    metrics_summary: human-readable string of key KPIs and values.
    severity_items: list of strings describing critical/watch items.
    """
    severity_text = "\n".join(severity_items) if severity_items else "No critical or watch items."

    user_prompt = f"""Client: {client_name} ({client_type})
Platform: {platform}
Mode: {mode}

Key metrics:
{metrics_summary}

Severity flags:
{severity_text}

Write a 2-4 sentence interpretation of this platform's performance. Focus on what's notable, the likely cause, and what to investigate first."""

    client = _get_client()

    try:
        response = client.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=300,
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_prompt}],
        )
        return response.content[0].text.strip()
    except Exception as e:
        logger.error(f"Claude interpretation failed: {e}")
        return f"[Interpretation unavailable: {e}]"
