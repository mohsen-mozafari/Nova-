from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd

PYTHON_DIR = Path(__file__).parent / "android" / "app" / "src" / "main" / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))
spec = importlib.util.spec_from_file_location(
    "_nova_android_news_filter_test", PYTHON_DIR / "news_analyzer.py"
)
if spec is None or spec.loader is None:
    raise ImportError("Could not load the Android news_analyzer module")
news_analyzer = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = news_analyzer
spec.loader.exec_module(news_analyzer)


def test_persian_gold_market_headline_is_kept():
    assert news_analyzer.is_market_economic_news(
        "افزایش قیمت طلا در بازار تهران",
        "نرخ ارز و معاملات صندوق‌های طلا نیز بررسی شد.",
        target="gold",
    )


def test_international_crypto_market_headline_is_kept():
    assert news_analyzer.is_market_economic_news(
        "Bitcoin price rises as ETF inflows increase",
        "Spot market trading volume and institutional demand grow.",
        target="btc",
    )


def test_macro_rate_news_is_relevant_to_market_assets():
    assert news_analyzer.is_market_economic_news(
        "Federal Reserve signals a possible interest-rate cut",
        "Treasury yields and the dollar move after the central-bank statement.",
        target="silver",
    )


def test_persian_football_news_is_rejected_even_with_market_words():
    assert not news_analyzer.is_market_economic_news(
        "بازار فوتبال و لیگ برتر؛ برنامه مسابقات و بازیکنان",
        "تیم‌ها برای قهرمانی و جام جهانی رقابت می‌کنند.",
        target="all",
    )


def test_english_sports_news_is_rejected_even_with_gold_mention():
    assert not news_analyzer.is_market_economic_news(
        "Football player wins a gold medal after the final match",
        "Champions League team celebrates the tournament victory.",
        target="gold",
    )


def test_usd_filter_keeps_only_explicit_dollar_and_fx_headlines():
    assert news_analyzer.is_market_economic_news(
        "دلار آزاد پس از تصمیم بانک مرکزی تغییر کرد",
        "شاخص دلار و نرخ ارز در بازارهای مالی نوسان داشتند.",
        target="usd",
    )
    assert not news_analyzer.is_market_economic_news(
        "Bitcoin rises after spot ETF inflows",
        "Crypto market volume increases.",
        target="usd",
    )


def test_general_non_economic_news_is_rejected():
    assert not news_analyzer.is_market_economic_news(
        "Local arts festival opens this weekend",
        "Artists and musicians perform at the city event.",
        target="all",
    )


def test_news_sentiment_scoring_drops_unrelated_sports_articles():
    frame = pd.DataFrame([
        {
            "title": "Gold prices rise in the local market",
            "description": "The price of gold bullion increased.",
            "source": "IRNA",
            "published_at": None,
            "available_at": pd.Timestamp.now(tz="UTC").isoformat(),
        },
        {
            "title": "Football player wins a gold medal",
            "description": "The team wins the final match.",
            "source": "IRNA",
            "published_at": None,
        },
    ])
    result = news_analyzer.news_event_score(frame, target="gold")
    assert result["input_article_count"] == 2
    assert result["article_count"] == 1
    assert result["filtered_out"] == 1
