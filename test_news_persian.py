"""Regression tests for Persian financial-news detection.

Before the fix, a Persian headline produced event_types=[], sentiment=0,
relevance=0, asset_impact=0 because the tokenizer and lexicons were ASCII-only.
This is a first, targeted Persian pass — not a complete Persian financial-NLP
layer (deeper event-sign causality, negation scope and entity linking remain
open).
"""
from news_intelligence import normalize_article, aggregate, _count_persian_sentiment


def _agg(fa):
    return aggregate([{"title": fa, "source": "x", "published_at": "2026-08-18T10:00:00Z"}])


def test_persian_rate_cut_and_gold_detected():
    n = normalize_article({"title": "بانک مرکزی آمریکا نرخ بهره را کاهش داد و طلا رشد کرد"})
    assert "rates" in n["event_types"]
    assert "precious_metals" in n["event_types"]
    assert n["relevance"] > 0.0
    assert n["sentiment"] > 0.0  # dovish + rise
    impact = _agg("بانک مرکزی آمریکا نرخ بهره را کاهش داد و طلا رشد کرد")["asset_impact"]
    assert any(v != 0.0 for v in impact.values())  # was all-zero before


def test_persian_geopolitics_sanctions_detected():
    n = normalize_article({"title": "تحریم‌های جدید علیه ایران اعمال شد و طلا صعود کرد"})
    assert "geopolitics" in n["event_types"]
    assert "iran_fx" in n["event_types"]
    assert n["relevance"] > 0.5


def test_persian_negation_flips_polarity():
    pos, neg = _count_persian_sentiment("رشد")
    assert pos == 1 and neg == 0
    pos2, neg2 = _count_persian_sentiment("بدون رشد")  # negated
    assert neg2 == 1 and pos2 == 0


def test_english_news_unchanged():
    n = normalize_article({"title": "Fed cuts interest rate, gold rallies"})
    assert "rates" in n["event_types"] and "precious_metals" in n["event_types"]
    assert n["sentiment"] > 0.0
