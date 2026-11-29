from __future__ import annotations

import pandas as pd

import news_analyzer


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
