"""Conservative meta-labeling: decide whether an existing directional signal is worth taking."""
from __future__ import annotations

import numpy as np


def trade_quality(prob_up: float | None, direction: str, expected_net_return_pct: float | None,
                  data_quality: float, calibration_quality: float, regime_confidence: float) -> dict:
    if prob_up is None:
        return {"quality": 0.0, "take": False, "reason": "missing_direction_probability"}
    p = float(prob_up if direction == "BUY" else 1.0 - prob_up if direction == "SELL" else 0.5)
    edge = max(0.0, min(1.0, (p - 0.5) * 2.0))
    ev = 0.5 if expected_net_return_pct is None else float(np.clip((expected_net_return_pct + 1.0) / 3.0, 0.0, 1.0))
    quality = 100.0 * (0.45 * edge + 0.25 * ev + 0.20 * float(np.clip(data_quality, 0, 1)) + 0.10 * float(np.clip(regime_confidence * calibration_quality, 0, 1)))
    take = p >= 0.55 and (expected_net_return_pct is None or expected_net_return_pct > 0)
    return {"quality": round(float(quality), 2), "take": bool(take), "directional_probability": round(p, 6)}
