from pathlib import Path

import pytest
from parsel import Selector

import mdcx.crawlers.javtrailers as module
from mdcx.config.enums import Language
from mdcx.crawlers.base.types import CrawlerNotFound
from mdcx.crawlers.javtrailers import (
    JavtrailersCrawler,
    build_image_urls,
    cast_names,
    clean_title,
    extrafanart_from_gallery,
    normalize_number,
    parse_release,
    parse_runtime,
    parse_site_date,
    pick_trailer,
    search_block,
    split_cast_name,
    video_block,
)
from mdcx.models.types import CrawlerInput

DATA = Path(__file__).parent / "data" / "javtrailers"


def _html(name: str) -> str:
    return (DATA / name).read_text(encoding="utf-8")


def _ctx(number: str):
    crawler = JavtrailersCrawler(client=None)
    crawler_input = CrawlerInput(
        appoint_number="",
        appoint_url="",
        file_path=None,
        mosaic="",
        number=number,
        short_number="",
        language=Language.UNDEFINED,
        org_language=Language.UNDEFINED,
    )
    return crawler, crawler.new_context(crawler_input)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("SSIS001", "SSIS-001"),
        ("ssis-001", "SSIS-001"),
        ("SSIS-001", "SSIS-001"),
        ("SSIS 001", "SSIS-001"),
        ("SSIS-001-C", "SSIS-001"),
        ("SSIS-001-UC", "SSIS-001"),
        ("SSIS-001 中文字幕", "SSIS-001"),
        ("ＳＳＩＳ－００１", "SSIS-001"),
        ("ABP-001", "ABP-001"),
        ("FC2-PPV-1234567", "FC2-PPV-1234567"),
        ("SNOS-606", "SNOS-606"),
        ("", ""),
    ],
)
def test_normalize_number(raw: str, expected: str):
    assert normalize_number(raw) == expected


def test_decode_nuxt_reads_detail_payload():
    video = video_block(_html("detail_ssis00001.html"))
    assert video is not None
    assert video["dvdId"] == "SSIS-001"
    assert video["contentId"] == "ssis00001"
    assert [cast["jpName"] for cast in video["casts"]] == ["葵つかさ", "乙白さやか"]
    assert video["releaseDate"].startswith("2021-02-17")
    assert video["duration"] == 147
    assert video["studio"]["jpName"] == "エスワン ナンバーワンスタイル"
    assert "series" not in video
    assert len(video["gallery"]) == 10


def test_decode_nuxt_reads_series_when_present():
    video = video_block(_html("detail_sqte00628.html"))
    assert video is not None
    assert video["series"]["jpName"] == "いつでも使えるオナホ後輩"


def test_search_block_hits_are_ordered_but_must_match_exactly():
    block = search_block(_html("search_ssis001.html"))
    assert block is not None
    assert block["hits"][0]["dvdId"] == "SSIS-001"
    crawler = JavtrailersCrawler(client=None)
    assert crawler._pick_exact(block["hits"], "SSIS-001")["contentId"] == "ssis00001"
    assert crawler._pick_exact(block["hits"], "ABC-999") is None


def test_parse_date_and_runtime():
    assert parse_release("2021-02-17T16:00:00.000Z") == "2021-02-17"
    assert parse_release("") == ""
    assert parse_site_date("17 Feb 2021") == "2021-02-17"
    assert parse_site_date("08 Jan 2027") == "2027-01-08"
    assert parse_site_date("--") == ""
    assert parse_runtime(147) == "147"
    assert parse_runtime("147 分") == "147"
    assert parse_runtime(None) == ""


def test_cast_alias_split():
    assert split_cast_name("水咲ローラ（滝澤ローラ）") == ("水咲ローラ", "滝澤ローラ")
    assert split_cast_name("葵つかさ") == ("葵つかさ", "")
    main, all_names = cast_names([{"jpName": "水咲ローラ（滝澤ローラ）"}, {"jpName": "葵つかさ"}])
    assert main == ["水咲ローラ", "葵つかさ"]
    assert all_names == ["水咲ローラ", "滝澤ローラ", "葵つかさ"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("SSIS-001 テスト 葵つかさ 乙白さやか", "テスト"),
        ("一ヶ月間の禁欲 葵つかさ 乙白さやか", "一ヶ月間の禁欲"),
        ("水咲ローラがご奉仕しちゃう", "水咲ローラがご奉仕しちゃう"),
        ("SSIS-001", ""),
    ],
)
def test_clean_title_strips_number_and_trailing_actors(raw: str, expected: str):
    assert clean_title(raw, "SSIS-001", ["葵つかさ", "乙白さやか"]) == expected


def test_build_image_urls():
    urls = build_image_urls("118abp00001")
    assert urls["thumb"].endswith("/118abp00001/118abp00001pl.w800.webp")
    assert urls["poster"].endswith("/118abp00001/118abp00001ps.w360.webp")
    assert build_image_urls("") == {"thumb": "", "poster": ""}


def test_pick_trailer_keeps_mp4_and_drops_hls():
    assert pick_trailer(video_block(_html("detail_ssis00001.html"))).endswith("ssis00001_dmb_w.mp4")
    # 新片的 trailer / trailerG 都是 m3u8，不能写进 NFO
    assert pick_trailer(video_block(_html("detail_snos00606.html"))) == ""
    assert pick_trailer(video_block(_html("detail_sqte00628.html"))) == ""


def test_extrafanart_rewrites_dmm_thumbnail_to_large():
    gallery = [
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001-1.jpg",
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001-2.jpg",
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001-1.jpg",
    ]
    assert extrafanart_from_gallery(gallery) == [
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-1.jpg",
        "https://pics.dmm.co.jp/digital/video/ssis00001/ssis00001jp-2.jpg",
    ]


@pytest.mark.asyncio
async def test_parse_search_page_returns_detail_url_from_content_id():
    crawler, ctx = _ctx("SSIS-001")
    url = await crawler._parse_search_page(ctx, Selector(text=_html("search_ssis001.html")), "x")
    assert url == "https://javtrailers.com/ja/video/ssis00001"
    assert ctx.content_id == "ssis00001"


@pytest.mark.asyncio
async def test_parse_search_page_rejects_fuzzy_hit():
    crawler, ctx = _ctx("ABC-999")
    with pytest.raises(CrawlerNotFound):
        await crawler._parse_search_page(ctx, Selector(text=_html("search_ssis001.html")), "x")


@pytest.mark.asyncio
async def test_parse_detail_page_from_payload():
    crawler, ctx = _ctx("SSIS-001")
    data = await crawler._parse_detail_page(
        ctx, Selector(text=_html("detail_ssis00001.html")), "https://javtrailers.com/ja/video/ssis00001"
    )
    assert data is not None
    assert data.number == "SSIS-001"
    assert data.release == "2021-02-17"
    assert data.year == "2021"
    assert data.runtime == "147"
    assert data.studio == "エスワン ナンバーワンスタイル"
    assert data.actors == ["葵つかさ", "乙白さやか"]
    assert data.tags[:2] == ["美乳", "美少女"]
    assert data.thumb.endswith("ssis00001pl.w800.webp")
    assert data.poster.endswith("ssis00001ps.w360.webp")
    assert data.mosaic == "有码"
    assert len(data.extrafanart) == 10
    assert data.trailer.endswith("ssis00001_dmb_w.mp4")
    assert data.title.startswith("一ヶ月間の禁欲")


@pytest.mark.asyncio
async def test_parse_detail_page_keeps_series_when_provided():
    crawler, ctx = _ctx("SQTE-628")
    data = await crawler._parse_detail_page(
        ctx, Selector(text=_html("detail_sqte00628.html")), "https://javtrailers.com/ja/video/sqte00628"
    )
    assert data is not None
    assert data.series == "いつでも使えるオナホ後輩"


@pytest.mark.asyncio
async def test_parse_detail_page_rejects_number_mismatch():
    crawler, ctx = _ctx("ABC-999")
    with pytest.raises(CrawlerNotFound):
        await crawler._parse_detail_page(
            ctx, Selector(text=_html("detail_ssis00001.html")), "https://javtrailers.com/ja/video/ssis00001"
        )


@pytest.mark.asyncio
async def test_html_fallback_when_payload_missing(monkeypatch: pytest.MonkeyPatch):
    crawler, ctx = _ctx("SSIS-001")
    html = _html("detail_ssis00001.html")
    stripped = module._SEARCH_SCRIPT_RE.sub("", html)
    data = await crawler._parse_detail_page(ctx, Selector(text=stripped), "https://javtrailers.com/ja/video/ssis00001")
    assert data is not None
    assert data.number == "SSIS-001"
    assert data.release == "2021-02-17"
    assert data.runtime == "147"
    assert data.studio == "エスワン ナンバーワンスタイル"
    assert data.actors == ["葵つかさ", "乙白さやか"]
    assert data.tags == ["美乳", "美少女", "寝取り・寝取られ", "ドラマ", "3P・4P", "ギリモザ", "ハイビジョン"]


@pytest.mark.asyncio
async def test_post_process_drops_extrafanart_when_probe_fails(monkeypatch: pytest.MonkeyPatch):
    async def fake_check_url(url: str):
        return None

    monkeypatch.setattr("mdcx.base.web.check_url", fake_check_url)

    crawler, ctx = _ctx("SSIS-001")
    data = await crawler._parse_detail_page(
        ctx, Selector(text=_html("detail_ssis00001.html")), "https://javtrailers.com/ja/video/ssis00001"
    )
    result = data.to_result()
    processed = await crawler.post_process(ctx, result)
    assert processed.extrafanart == []
    assert processed.image_download is True


def test_web_dic_contains_javtrailers():
    from mdcx.config.enums import Website
    from mdcx.manual import ManualConfig

    assert ManualConfig.WEB_DIC["javtrailers"] is Website.JAVTRAILERS
