"""ThePornDB 限流与字段容错回归测试（对应上游 ef2c27e5 / da3573ec / 2676dd39）。"""

import pytest

from mdcx.crawlers.theporndb import day_diff, is_rate_limited, iter_names, read_data
from mdcx.web_async import AsyncWebLimiters


def test_is_rate_limited_recognizes_429_and_cooldown():
    assert is_rate_limited("HTTP 429")
    assert is_rate_limited("站点限流冷却中，跳过本次请求")
    assert not is_rate_limited("HTTP 404")
    assert not is_rate_limited(None)


def test_theporndb_host_rate_is_tightened(monkeypatch):
    seen = {}

    class FakeLimiter:
        def __init__(self, rate, period=1):
            seen["rate"] = rate

    monkeypatch.setattr("mdcx.web_async.AsyncLimiter", FakeLimiter)
    limiters = AsyncWebLimiters()
    limiters.get("api.theporndb.net")
    assert seen["rate"] == 1.5
    # 其它域名保持默认
    limiters.get("example.com")
    assert seen["rate"] == 8.0
    assert AsyncWebLimiters.HOST_RATE_OVERRIDES["api.theporndb.net"] == 1.5


def test_iter_names_tolerates_dirty_data():
    assert iter_names([{"name": "A"}, None, {"name": ""}, {"name": "B"}]) == ["A", "B"]
    assert iter_names(None) == []


def test_read_data_uses_directors_array_and_skips_actor_without_gender():
    data = {
        "title": "T",
        "directors": [{"name": "D1"}, {"name": "D2"}],
        "tags": [{"name": "Tag"}],
        "performers": [
            {"name": "Actor A", "parent": {"extras": {"gender": "Female"}}},
            {"name": "Actor B"},  # 缺 gender，不应截断后续
            {"name": "Actor C", "parent": {"extras": {"gender": "Female"}}},
        ],
    }
    result = read_data(data, "scenes")
    assert result.directors == ["D1", "D2"]
    assert result.actors == ["Actor A", "Actor B", "Actor C"]


def test_day_diff_allows_one_day_offset():
    assert day_diff("2026-02-23", "2026-02-24") == 1
    assert day_diff("2026-02-23", "2026-02-23") == 0
    assert day_diff("2026-02-23", "bad") is None
