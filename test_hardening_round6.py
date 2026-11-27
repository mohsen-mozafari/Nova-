import pandas as pd


def _hourly(n=40, start="2026-08-18T00:00:00Z"):
    d = pd.date_range(start, periods=n, freq="h", tz="UTC")
    c = pd.Series(range(n), dtype=float) + 100
    return pd.DataFrame({"date": d, "open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1000.0})


def test_unified_closed_timestamp_does_not_accept_open_bar():
    from unified_signal_provider import UnifiedCryptoSignalProvider
    df = _hourly(40)
    now = df.date.iloc[-1] + pd.Timedelta(minutes=15)
    closed = UnifiedCryptoSignalProvider._closed_view(df, now=now)[0]
    assert closed.date.iloc[-1] == df.date.iloc[-2]
    assert len(closed) == len(df) - 1


def test_unified_closed_timestamp_accepts_finished_bar():
    from unified_signal_provider import UnifiedCryptoSignalProvider
    df = _hourly(40)
    now = df.date.iloc[-1] + pd.Timedelta(hours=1)
    closed = UnifiedCryptoSignalProvider._closed_view(df, now=now)[0]
    assert closed.date.iloc[-1] == df.date.iloc[-1]


def test_pit_latest_revision_resolution(tmp_path, monkeypatch):
    import point_in_time_store as pit
    monkeypatch.setattr(pit, "PIT_DATA_DIR", tmp_path)
    pit.append_event("news", {"event_id": "E1", "title": "v0"}, event_id="E1", revision=0,
                     event_time="2026-08-18T10:00:00Z", available_at="2026-08-18T10:05:00Z")
    pit.append_event("news", {"event_id": "E1", "title": "v1"}, event_id="E1", revision=1,
                     event_time="2026-08-18T10:00:00Z", available_at="2026-08-18T10:30:00Z")
    early = pit.iter_asof("news", "2026-08-18T10:20:00Z")
    late = pit.iter_asof("news", "2026-08-18T11:00:00Z")
    assert len(early) == 1 and early[0]["payload"]["title"] == "v0"
    assert len(late) == 1 and late[0]["payload"]["title"] == "v1"
    assert len(pit.iter_asof("news", "2026-08-18T11:00:00Z", latest_revision=False)) == 2


def test_decision_snapshot_has_stable_hash():
    from decision_snapshot import DecisionSnapshot
    s1 = DecisionSnapshot.from_timestamps(symbol="BTC/USDT", market_timestamp="2026-08-18T10:00:00Z",
                                           decision_timestamp="2026-08-18T10:05:00Z",
                                           data_available_at="2026-08-18T10:01:00Z", model_version="m1")
    s2 = DecisionSnapshot.from_timestamps(symbol="BTC/USDT", market_timestamp="2026-08-18T10:00:00Z",
                                           decision_timestamp="2026-08-18T10:05:00Z",
                                           data_available_at="2026-08-18T10:01:00Z", model_version="m1")
    assert s1.hash() == s2.hash()
    assert s1.to_dict()["closed_bar"] is True


def test_real_api_backtest_parser_and_stress_import():
    import real_api_backtest as mod
    p = mod.build_parser().parse_args(["--start", "2025-01-01", "--end", "2025-01-03"])
    assert p.start == "2025-01-01" and p.end == "2025-01-03"


def test_real_api_backtest_reports_failures_instead_of_silently_claiming_success(tmp_path, monkeypatch):
    import real_api_backtest as mod
    monkeypatch.setattr(mod, "acquire", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.chdir(tmp_path)
    rc = mod.main(["--start", "2025-01-01", "--end", "2025-01-03", "--output-dir", str(tmp_path / "hist"), "--report", str(tmp_path / "r.json")])
    assert rc == 2
    report = __import__("json").loads((tmp_path / "r.json").read_text())
    assert len(report["acquisition_failures"]) >= 1
