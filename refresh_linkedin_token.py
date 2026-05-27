"""
Interactive LinkedIn OAuth helper — use when the refresh token expires.

LinkedIn refresh tokens last ~12 months. When the routine fails with
a LinkedInAuthError, run this script to obtain a new token pair.

Usage:
    python refresh_linkedin_token.py

It will:
  1. Print an authorization URL — open it in your browser.
  2. After authorizing, paste the redirect URL or the 'code' parameter.
  3. Exchange the code for access + refresh tokens.
  4. Write the new tokens to .env automatically.

Required scopes: r_ads, r_ads_reporting, r_organization_social
"""
import os
import re
import sys
import urllib.parse
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

CLIENT_ID = os.getenv("LINKEDIN_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("LINKEDIN_CLIENT_SECRET", "")
REDIRECT_URI = "https://www.linkedin.com/developers/tools/oauth/redirect"  # default LinkedIn dev redirect

SCOPES = ["r_ads", "r_ads_reporting", "r_organization_social"]
AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"


def build_auth_url() -> str:
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "scope": " ".join(SCOPES),
        "state": "linkedin_reauth",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code(code: str) -> dict:
    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        print(f"\nToken exchange failed ({resp.status_code}):\n{resp.text}")
        sys.exit(1)
    return resp.json()


def patch_env(access_token: str, refresh_token: str) -> None:
    env_path = Path(".env")
    if not env_path.exists():
        env_path.write_text("")

    text = env_path.read_text()

    def _replace_or_append(key: str, value: str, text: str) -> str:
        if re.search(rf"^{key}=", text, re.MULTILINE):
            return re.sub(rf"^{key}=.*$", f"{key}={value}", text, flags=re.MULTILINE)
        return text.rstrip("\n") + f"\n{key}={value}\n"

    text = _replace_or_append("LINKEDIN_ACCESS_TOKEN", access_token, text)
    text = _replace_or_append("LINKEDIN_REFRESH_TOKEN", refresh_token, text)
    env_path.write_text(text)
    print(f"\n.env updated with new tokens.")


def main():
    if not CLIENT_ID or not CLIENT_SECRET:
        print("Error: LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET must be set in .env")
        sys.exit(1)

    print("\n── LinkedIn Re-Authentication ─────────────────────────────────")
    print(f"\nRequired scopes: {', '.join(SCOPES)}")
    print("\nStep 1 — Open this URL in your browser:\n")
    print(build_auth_url())
    print("\nStep 2 — After authorizing, paste the full redirect URL (or just the 'code' parameter value):")

    raw = input("> ").strip()

    # Accept either full URL or bare code
    if raw.startswith("http"):
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        code = qs.get("code", [None])[0]
        if not code:
            print("Could not extract 'code' from URL.")
            sys.exit(1)
    else:
        code = raw

    print("\nExchanging code for tokens...")
    tokens = exchange_code(code)

    access_token = tokens.get("access_token")
    refresh_token = tokens.get("refresh_token")
    expires_in = tokens.get("expires_in", "unknown")

    if not access_token:
        print(f"No access_token in response: {tokens}")
        sys.exit(1)

    patch_env(access_token, refresh_token or "")

    print(f"  Access token: {access_token[:20]}...  (expires in {expires_in}s)")
    if refresh_token:
        print(f"  Refresh token: {refresh_token[:20]}...")
    else:
        print("  Warning: No refresh token returned. LinkedIn may not have issued one.")

    print("\nDone. Run python validate_clients.py to confirm LinkedIn access.")


if __name__ == "__main__":
    main()
