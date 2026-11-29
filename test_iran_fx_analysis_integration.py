from data_fetcher import generate_synthetic_data
from multi_factor import analyze_crypto, analyze_gold_silver_fund


def _has_factor(report, name):
    return any(factor.name == name for factor in report.factors)


def test_free_market_usd_and_usdt_history_reach_fund_factor_engine():
    fund = generate_synthetic_data(90, seed=701, start_price=50_000)
    metal = generate_synthetic_data(90, seed=702, start_price=2_000)
    dxy = generate_synthetic_data(90, seed=703, start_price=100)
    usdt_irt = generate_synthetic_data(90, seed=704, start_price=300_000)
    usd_free = generate_synthetic_data(90, seed=705, start_price=300_000)

    report = analyze_gold_silver_fund(
        "عیار (طلا)",
        fund,
        metal,
        dxy,
        usdt_irt,
        use_news=False,
        usd_free_market_df=usd_free,
    )

    assert _has_factor(report, "افت ارزش ریال (تتر)")
    assert _has_factor(report, "روند دلار آزاد بازار ایران")


def test_free_market_usd_and_usdt_history_are_context_only_for_crypto():
    crypto = generate_synthetic_data(90, seed=706, start_price=60_000)
    usdt_irt = generate_synthetic_data(90, seed=707, start_price=300_000)
    usd_free = generate_synthetic_data(90, seed=708, start_price=300_000)

    report = analyze_crypto(
        "BTC/Binance",
        crypto,
        use_news=False,
        usdt_irt_df=usdt_irt,
        usd_free_market_df=usd_free,
    )

    # FX references remain available for audit but are not directional votes.
    assert not _has_factor(report, "افت ارزش ریال (تتر)")
    assert not _has_factor(report, "روند دلار آزاد بازار ایران")
    context = report.metadata["currency_context"]
    assert context["directional_influence"] is False
    assert context["usdt_irt"]["available"] is True
    assert context["usd_free_market_irt"]["available"] is True
