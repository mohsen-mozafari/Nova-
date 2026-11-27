import pytest
from market_research_framework import ResearchConfig
from research_lock import create_lock, read_lock, assert_matches


def test_research_lock_is_single_use(tmp_path):
    cfg = ResearchConfig(final_test_bars=100)
    p = create_lock(tmp_path / "lock.json", dataset_hash="abc", cfg=cfg, strategy="s", dataset_end="2026-01-01T00:00:00Z")
    data = read_lock(p)
    assert data["status"] == "LOCKED_UNSCORED"
    assert_matches(data, dataset_hash="abc", cfg=cfg, strategy="s")
    data["status"] = "SCORED"
    p.write_text(__import__('json').dumps(data), encoding='utf-8')
    with pytest.raises(RuntimeError):
        assert_matches(read_lock(p), dataset_hash="abc", cfg=cfg, strategy="s")


def test_research_lock_rejects_config_or_dataset_mismatch(tmp_path):
    cfg = ResearchConfig(final_test_bars=100)
    p = create_lock(tmp_path / "lock.json", dataset_hash="abc", cfg=cfg, strategy="s", dataset_end="2026-01-01T00:00:00Z")
    lock = read_lock(p)
    with pytest.raises(ValueError):
        assert_matches(lock, dataset_hash="different", cfg=cfg, strategy="s")
    with pytest.raises(ValueError):
        assert_matches(lock, dataset_hash="abc", cfg=ResearchConfig(final_test_bars=101), strategy="s")
