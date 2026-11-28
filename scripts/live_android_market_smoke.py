#!/usr/bin/env python3
"""Live end-to-end smoke test for the exact Android NOVA analysis bridge.

This uses the Android-bundled Python modules and the same bridge/service path as
the APK. It deliberately disables optional news, AI, order-book and journaling
so the test isolates the four mandatory public market-data instruments.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID_PYTHON = ROOT / "android" / "app" / "src" / "main" / "python"
sys.path.insert(0, str(ANDROID_PYTHON))

# The test is strictly read-only and must not depend on private API credentials.
for name in (
    "GEMINI_API_KEY", "XAI_API_KEY", "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID", "OPENROUTER_API_KEY", "FIRECRAWL_API_KEY",
):
    os.environ[name] = ""

state_dir = Path(tempfile.mkdtemp(prefix="nova-live-android-smoke-"))
os.environ["TRADINGBOT_STATE_DIR"] = str(state_dir)

from android_bridge import initialize, analysis_json  # noqa: E402


def main() -> int:
    initialized = json.loads(initialize(
        str(state_dir),
        gemini_api_key="",
        newsapi_key="",
        mobile_runtime=True,
        xai_api_key="",
        cloudflare_token="",
        cloudflare_account_id="",
        openrouter_api_key="",
        firecrawl_api_key="",
    ))
    if not initialized.get("ok"):
        print(json.dumps({"stage": "initialize", "response": initialized}, ensure_ascii=False))
        return 3

    raw = analysis_json(
        False,  # live provider data, never synthetic
        False,  # RSS/news is optional and excluded from this provider test
        False,  # no paid/external AI dependency
        False,  # live order book is optional and excluded
        False,  # do not write to journal
    )
    try:
        payload = json.loads(raw)
    except Exception as exc:
        print(json.dumps({"stage": "analysis_json_decode", "error": str(exc), "raw": raw[:4000]}, ensure_ascii=False))
        return 4

    if not payload.get("ok"):
        print(json.dumps({"stage": "analysis_bridge", "response": payload}, ensure_ascii=False, indent=2))
        return 5

    result = payload.get("result") or {}
    assets = result.get("assets") or []
    diagnostics = result.get("diagnostics") or {}
    report = {
        "stage": "complete",
        "initialize": initialized,
        "data_mode": result.get("data_mode"),
        "asset_count": result.get("asset_count"),
        "required_asset_count": result.get("required_asset_count"),
        "complete_watchlist": result.get("complete_watchlist"),
        "missing_assets": result.get("missing_assets"),
        "validation": result.get("validation"),
        "assets": [
            {
                "symbol": item.get("symbol"),
                "price": item.get("price"),
                "as_of": item.get("as_of"),
                "data_quality": item.get("data_quality"),
                "data_source": item.get("data_source"),
                "data_sources": item.get("data_sources"),
            }
            for item in assets
        ],
        "diagnostics": diagnostics,
        "note": result.get("note"),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))

    return 0 if result.get("complete_watchlist") is True and len(assets) == 4 else 2


if __name__ == "__main__":
    raise SystemExit(main())
