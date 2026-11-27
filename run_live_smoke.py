"""CLI wrapper for NOVA's read-only live integration smoke test."""
from integration_health import run_live_smoke
import json

if __name__ == "__main__":
    report = run_live_smoke(include_gemini=True, timeout=8.0)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["counts"]["FAIL"]:
        raise SystemExit(2)
