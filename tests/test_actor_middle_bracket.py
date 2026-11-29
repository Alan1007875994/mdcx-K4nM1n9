"""Middle-bracket actor credits only reuse already-fetched plain names; all data is fictional."""

import copy

import pytest
from lxml import etree

from mdcx.config.enums import FieldRule, FixedScrapingType, Language, Website
from mdcx.config.manager import manager
from mdcx.config.models import Config, FieldConfig
from mdcx.config.resources import resources
from mdcx.core.file_crawler import FileScraper, ScrapeClassification, apply_scrape_classification
from mdcx.core.translate import map_actor_names
from mdcx.core.utils import deal_some_field
from mdcx.gen.field_enums import CrawlerResultFields
from mdcx.models.log_buffer import LogBuffer
from mdcx.models.types import CrawlerDebugInfo, CrawlerInput, CrawlerResponse, CrawlerResult, CrawlersResult

MIDDLE = "星野(月野)甲"
MIDDLE_FULL = "星野（月野）甲"
CLEAN = "星野甲"
PREFIX = "星野"
OTHER_ACTOR = "空野丙"
UNRELATED = "雨野丁"
UNRESOLVED = "\n ⚪ 演员署名未确认"


@pytest.fixture
def setup_credits(monkeypatch):
    config = Config()
    config.actor_realname = False
    monkeypatch.setattr(manager, "config", config)
    monkeypatch.setattr(
        resources,
        "actor_mapping_data",
        etree.fromstring("""
        <html><a jp="星野甲" zh_cn="星野简甲" zh_tw="星野繁甲" keyword=",星野甲,月野乙,"/>
        <a jp="空野丙" zh_cn="空野简丙" zh_tw="空野繁丙" keyword=",空野丙,"/></html>
    """),
    )
    messages = []
    monkeypatch.setattr(LogBuffer.log(), "write", messages.append)
    return config, messages


def result(kind=FixedScrapingType.YOUMA):
    res = CrawlersResult.empty()
    res.number = "FICTION-001"
    res.scraping_type = kind
    res.actors = []
    res.all_actors = []
    return res


def _site_result(site, *, title="", actors=None, all_actors=None):
    data = CrawlerResult.empty()
    data.source = site.value
    data.external_id = f"{site.value}:test"
    data.title = title
    data.actors = list(actors or [])
    data.all_actors = list(all_actors or [])
    return data


class _RecordingCrawler:
    def __init__(self, site, records, data):
        self._site = site
        self._records = records
        self._data = data

    async def run(self, task_input):
        self._records.append(self._site)
        return CrawlerResponse(
            debug_info=CrawlerDebugInfo(execution_time=0.01),
            data=copy.deepcopy(self._data),
        )


class _RecordingProvider:
    def __init__(self, crawlers):
        self._crawlers = crawlers

    async def get(self, site):
        return self._crawlers[site]


def _youma_config():
    config = Config()
    config.fixed_scraping_type = FixedScrapingType.YOUMA
    for field in CrawlerResultFields:
        config.field_configs[field] = FieldConfig(site_prority=[Website.DMM])
    config.field_configs[CrawlerResultFields.ACTORS] = FieldConfig(site_prority=[Website.DMM, Website.AVBASE])
    config.field_configs[CrawlerResultFields.ALL_ACTORS] = FieldConfig(site_prority=[Website.DMM, Website.AVBASE])
    config.type_field_configs = {}
    return config


@pytest.mark.parametrize("brackets", [MIDDLE, MIDDLE_FULL])
@pytest.mark.parametrize("field", ["title", "originaltitle", "outline"])
def test_selects_clean_source_name_with_space_ignored(setup_credits, brackets, field):
    config, messages = setup_credits
    config.fields_rule = [FieldRule.DEL_CHAR]
    res = result()
    res.actors = [brackets]
    res.all_actors = [brackets, CLEAN, "月野"]
    res.work_actor_source_names = [brackets, CLEAN]
    setattr(res, field, "虚构作品 星野 甲")
    deal_some_field(res)
    assert res.actors == [CLEAN]
    assert res.all_actors == [CLEAN, "月野"]
    assert res._work_actor_credits == ({CLEAN}, set())
    assert not messages
    # A later translated title cannot change a decision made from the pre-translation text.
    res.title = ""
    res.originaltitle = ""
    res.outline = ""
    deal_some_field(res)
    assert res.actors == [CLEAN]


def test_merged_all_actors_is_used_when_no_site_pool_exists(setup_credits):
    config, messages = setup_credits
    config.fields_rule = [FieldRule.DEL_CHAR]
    res = result()
    res.actors = [MIDDLE]
    res.all_actors = [MIDDLE, CLEAN]
    res.title = "虚构作品 星野甲"
    deal_some_field(res)
    assert res.actors == [CLEAN]
    assert res.all_actors == [CLEAN]
    assert not messages


@pytest.mark.parametrize("text", ["虚构作品", "虚构作品 星野甲 星野"])
@pytest.mark.parametrize("del_char", [False, True])
def test_zero_or_multiple_candidates_keep_raw_value(setup_credits, text, del_char):
    config, messages = setup_credits
    config.fields_rule = [FieldRule.DEL_CHAR] if del_char else []
    res = result()
    res.actors = [MIDDLE]
    res.all_actors = [MIDDLE]
    res.work_actor_source_names = [MIDDLE, CLEAN, PREFIX]
    res.title = text
    deal_some_field(res)
    res.title = CLEAN
    deal_some_field(res)
    assert res.actors == [MIDDLE]
    assert res.all_actors == [MIDDLE]
    assert res._work_actor_credits == (set(), {MIDDLE})
    assert messages == [UNRESOLVED]


@pytest.mark.parametrize("del_char", [False, True])
def test_single_source_cannot_invent_a_name(setup_credits, del_char):
    config, messages = setup_credits
    config.fields_rule = [FieldRule.DEL_CHAR] if del_char else []
    res = result()
    res.actors = [MIDDLE]
    res.all_actors = [MIDDLE]
    res.work_actor_source_names = [MIDDLE]
    res.title = "虚构作品 星野甲"
    deal_some_field(res)
    assert res.actors == [MIDDLE]
    assert res.all_actors == [MIDDLE]
    assert messages == [UNRESOLVED]


def test_other_actor_and_unrelated_names_are_not_selected(setup_credits):
    config, messages = setup_credits
    res = result()
    res.actors = [MIDDLE, OTHER_ACTOR]
    res.all_actors = [MIDDLE, OTHER_ACTOR, UNRELATED, "月野"]
    res.work_actor_source_names = [MIDDLE, OTHER_ACTOR, UNRELATED, "月野"]
    res.title = f"虚构作品 {OTHER_ACTOR} {UNRELATED} 月野"
    deal_some_field(res)
    assert res.actors == [MIDDLE, OTHER_ACTOR]
    assert res.all_actors == [MIDDLE, OTHER_ACTOR, UNRELATED, "月野"]
    assert messages == [UNRESOLVED]


@pytest.mark.parametrize(
    ("kind", "raw", "del_char", "expected"),
    [
        (FixedScrapingType.YOUMA, "星野甲（月野乙）", False, "星野甲"),
        (FixedScrapingType.YOUMA, "星野甲", True, "星野甲"),
        (FixedScrapingType.SUREN, MIDDLE, False, MIDDLE),
        (FixedScrapingType.SUREN, MIDDLE, True, PREFIX),
        (FixedScrapingType.FC2, MIDDLE, False, MIDDLE),
        (FixedScrapingType.FC2, MIDDLE, True, PREFIX),
    ],
)
def test_out_of_scope_values_keep_previous_cleanup(setup_credits, kind, raw, del_char, expected):
    config, messages = setup_credits
    config.fields_rule = [FieldRule.DEL_CHAR] if del_char else []
    res = result(kind)
    res.actors = [raw]
    res.all_actors = [raw]
    res.work_actor_source_names = [raw, CLEAN]
    res.title = "虚构作品 星野甲"
    deal_some_field(res)
    assert res.actors == [expected]
    assert res.all_actors == [expected]
    if kind in (FixedScrapingType.SUREN, FixedScrapingType.FC2):
        assert not hasattr(res, "_work_actor_credits")
        assert not messages


def test_selected_middle_credit_uses_confirmed_mapping(setup_credits):
    config, _ = setup_credits
    config.fields_rule = [FieldRule.DEL_CHAR]
    for field in (CrawlerResultFields.ACTORS, CrawlerResultFields.ALL_ACTORS):
        config.get_field_config(field).language = Language.ZH_CN
        config.get_field_config(field).translate = True
    res = result()
    res.actors = [MIDDLE]
    res.all_actors = [MIDDLE]
    res.work_actor_source_names = [MIDDLE, CLEAN]
    res.title = "虚构作品 星野甲"
    deal_some_field(res)
    map_actor_names(res)
    assert res.actors == ["星野简甲"]


def test_space_insensitive_match_is_only_for_the_new_rule(setup_credits):
    config, messages = setup_credits
    res = result()
    res.actors = ["星野甲（月野乙）"]
    res.all_actors = ["星野甲（月野乙）"]
    res.title = "虚构作品 星野 甲"
    deal_some_field(res)
    assert res.actors == ["星野甲（月野乙）"]
    assert messages == [UNRESOLVED]


@pytest.mark.asyncio
async def test_source_pool_is_collected_without_changing_request_sequence(setup_credits):
    config, messages = setup_credits
    config.field_configs.update(_youma_config().field_configs)
    config.type_field_configs = {}

    async def run(actors):
        records = []
        provider = _RecordingProvider(
            {
                Website.DMM: _RecordingCrawler(
                    Website.DMM,
                    records,
                    _site_result(Website.DMM, title="虚构作品 星野 甲", actors=actors),
                ),
                Website.AVBASE: _RecordingCrawler(
                    Website.AVBASE,
                    records,
                    _site_result(Website.AVBASE, actors=[CLEAN], all_actors=[CLEAN]),
                ),
            }
        )
        task = CrawlerInput.empty()
        task.number = "FICTION-002"
        classification = ScrapeClassification(FixedScrapingType.YOUMA, "auto", sites=[Website.DMM, Website.AVBASE])
        res = await FileScraper(config, provider)._call_crawlers(task, classification)
        assert res is not None
        return records, res

    middle_records, res = await run([MIDDLE])
    plain_records, _ = await run([CLEAN])
    assert middle_records == plain_records == [Website.DMM, Website.AVBASE]
    assert res.work_actor_source_names == [MIDDLE, CLEAN]
    apply_scrape_classification(res, ScrapeClassification(FixedScrapingType.YOUMA, "auto"))
    deal_some_field(res)
    assert res.actors == [CLEAN]
    assert not messages
