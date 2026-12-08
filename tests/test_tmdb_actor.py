"""批次6：TMDb 演员补全核心逻辑测试（fork 适配版，只测本次新增的 tmdb_actor.py）。"""

import pytest

from mdcx.models.emby import EMbyActressInfo
from mdcx.tools.tmdb_actor import (
    _valid_date,
    get_tmdb_profile_path,
    merge_tmdb_actor_data,
)


def test_merge_fills_missing_fields_and_preserves_existing():
    actor = EMbyActressInfo(name="演员甲", server_id="s", id="p")
    actor.overview = "手工简介"
    actor.birthday = "2000-01-02"
    actor.provider_ids["Imdb"] = "nm-existing"

    data = {
        "id": 12,
        "birthday": "1994-08-26",
        "overview": "TMDb 简介",
        "external_ids": {"imdb_id": "nm-new", "twitter_id": "actor1"},
    }
    msgs = merge_tmdb_actor_data(actor, data)

    # 已有字段不被覆盖
    assert actor.overview == "手工简介"
    assert actor.birthday == "2000-01-02"
    assert actor.provider_ids["Imdb"] == "nm-existing"
    # 缺失字段被补齐
    assert actor.provider_ids["Tmdb"] == "12"
    assert actor.provider_ids["Twitter"] == "actor1"
    assert msgs


def test_merge_fills_empty_actor_fields():
    actor = EMbyActressInfo(name="演员乙", server_id="s", id="p")
    data = {
        "id": 99,
        "birthday": "1990-01-02",
        "place_of_birth": "日本, 东京",
        "biography": "bio",
        "external_ids": {"instagram_id": "ig1"},
    }
    merge_tmdb_actor_data(actor, data)
    assert actor.birthday == "1990-01-02"
    assert actor.year == "1990"
    assert "日本" in " ".join(actor.locations) or actor.locations
    assert actor.provider_ids["Tmdb"] == "99"
    assert actor.provider_ids["Instagram"] == "ig1"


def test_profile_path_uses_portrait_only():
    assert get_tmdb_profile_path({"profile_path": "/actor.jpg"}) == "/actor.jpg"
    assert get_tmdb_profile_path({"images": {"profiles": [{"file_path": "/p.jpg"}]}}) == "/p.jpg"
    assert get_tmdb_profile_path({}) == ""


@pytest.mark.parametrize(
    ("raw", "want"),
    [("1994-08-26", "1994-08-26"), ("1994", ""), ("", ""), ("not-a-date", "")],
)
def test_valid_date(raw, want):
    assert _valid_date(raw) == want
