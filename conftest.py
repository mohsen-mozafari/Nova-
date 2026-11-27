"""Isolate pytest state so test runs never pollute production artifacts."""
import os, tempfile

_state = tempfile.mkdtemp(prefix="tradingbot_pytest_state_")
os.environ.setdefault("TRADINGBOT_STATE_DIR", _state)
os.environ.setdefault("TRADINGBOT_PIT_DATA_DIR", os.path.join(_state, "pit_data"))
os.environ.setdefault("TRADINGBOT_DECISION_MODE", "paper")
