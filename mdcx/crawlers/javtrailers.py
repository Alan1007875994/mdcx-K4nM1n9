#!/usr/bin/env python3
"""JavTrailers 刮削器（有码日本 AV，DMM 数据体系）.

站点特征（2026-12 实测）:
- 服务端渲染，页内带 <script id="__NUXT_DATA__"> 的 devalue 数组，字段比 HTML 更全；
- 搜索入口 /ja/search/{番号}，24 条/页，精确命中通常在第 1 页首条，但**模糊命中会把别的番号排在前面**
  （实测 ABC-999 会返回 ABC-057），因此必须按 dvdId 严格比对；
- 详情页路由 /ja/video/{contentId}，contentId 与番号不同形（如 ABP-001 -> 118abp00001），
  只能从搜索结果里取，不能按番号拼；
- 封面/剧照/预告片均为绝对地址，图片可直接下载（无需 Referer）；
- 站点仅收录有码片；series 只有部分作品提供。

只读实现：本模块不写任何本地文件，图片/预告片的下载交给主流程。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, override
from urllib.parse import quote

from parsel import Selector

from ..config.models import Website
from ..models.types import CrawlerInput
from .base import BaseCrawler, Context, CrawlerData
from .base.types import NOT_SUPPORT, CrawlerNotFound

BASE_URL = "https://javtrailers.com"

# 全角字符 -> 半角
_ZENKAKU = str.maketrans(
    "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ－＿　",
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-_ ",
)
# 常见的中文字幕/破解后缀，站点按番号检索时不需要
_SUFFIX_RE = re.compile(r"[-_ ]?(?:C|U|UC|CH|K|中文字幕|字幕)$", re.IGNORECASE)
# 字母段 + 数字段，用来给无连字符的番号补连字符
_PLAIN_NUMBER_RE = re.compile(r"^([A-Z]+)[-_ ]?(\d+)$")

# devalue 里表示特殊包装的标签
_DEVMODE_TAGS = {
    "Reactive",
    "ShallowReactive",
    "Ref",
    "ShallowRef",
    "EmptyRef",
    "NuxtError",
    "Set",
    "Map",
    "Date",
    "BigInt",
    "RegExp",
    "URL",
}

_SEARCH_SCRIPT_RE = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)
_HTML_FIELD_RE = re.compile(r'<span class="font-weight-bold mr-3">([^<]+)</span>(.*?)</p>', re.S)
_HTML_TITLE_RE = re.compile(r'<h1 class="lead">(.*?)</h1>', re.S)
_POSTER_RE = re.compile(r"(https://images\.javtrailers\.com/[^\"]+pl\.w800\.webp)")
_THUMB_RE = re.compile(r"(https://images\.javtrailers\.com/[^\"]+ps\.w360\.webp)")
_TRAILER_RE = re.compile(r"(https://media\.javtrailers\.com/[^\"]+\.mp4)")
_GALLERY_RESAMPLE_RE = re.compile(r"-(\d+)\.jpg$")
_SITE_DATE_RE = re.compile(r"(\d{1,2}) (\w{3}) (\d{4})")
_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

# 搜索卡片里的详情链接（HTML 兜底用）
_CARD_LINK_RE = re.compile(r'<a href="(/video/[^"]+)"[^>]*class="video-link"[^>]*>.*?vid-title">([^<]+)</p>', re.S)


def normalize_number(raw: str) -> str:
    """番号规范化：全角转半角、转大写、去字幕后缀、无连字符时补连字符。"""
    text = str(raw or "").translate(_ZENKAKU).strip().upper()
    text = re.sub(r"\s+", " ", text)
    text = _SUFFIX_RE.sub("", text).strip()
    if "-" not in text and (match := _PLAIN_NUMBER_RE.match(text)):
        text = f"{match.group(1)}-{match.group(2)}"
    return text


def decode_nuxt(html: str) -> Any:
    """解析 `__NUXT_DATA__` 的 devalue 数组；结构不符时返回 None。"""
    match = _SEARCH_SCRIPT_RE.search(html or "")
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except (json.JSONDecodeError, TypeError):
        return None

    def resolve(index: Any, depth: int = 0) -> Any:
        if depth > 20:
            return "<deep>"
        value = payload[index] if isinstance(index, int) and 0 <= index < len(payload) else index
        if isinstance(value, dict):
            return {key: resolve(item, depth + 1) for key, item in value.items()}
        if isinstance(value, list):
            if value and isinstance(value[0], str) and value[0] in _DEVMODE_TAGS:
                tag = value[0]
                if tag == "Set":
                    return [resolve(item, depth + 1) for item in value[1:]]
                return resolve(value[1], depth + 1) if len(value) > 1 else None
            return [resolve(item, depth + 1) for item in value]
        return value

    return resolve(0)


def _nuxt_data(root: Any) -> dict:
    return root.get("data", {}) if isinstance(root, dict) else {}


def search_block(html: str) -> dict | None:
    """取搜索结果块（键名形如 search-{term}-{page}）。"""
    for key, value in _nuxt_data(decode_nuxt(html)).items():
        if key.startswith("search-") and isinstance(value, dict):
            return value
    return None


def video_block(html: str) -> dict | None:
    """取详情数据块（键名形如 video-{contentId}，排除 video-suggestions-*）。"""
    for key, value in _nuxt_data(decode_nuxt(html)).items():
        if key.startswith("video-") and "suggestions" not in key and isinstance(value, dict):
            video = value.get("video")
            if isinstance(video, dict):
                return video
    return None


def html_info(html: str) -> tuple[str, dict[str, str]]:
    """HTML 兜底：返回 (h1 标题, {标签: 值})。"""
    title = _HTML_TITLE_RE.search(html or "")
    fields: dict[str, str] = {}
    for match in _HTML_FIELD_RE.finditer(html or ""):
        label = match.group(1).strip().rstrip("：:")
        value = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        if label and value:
            fields[label] = value
    return (title.group(1).strip() if title else ""), fields


def html_field_links(html: str, label: str) -> list[str]:
    """从某个信息块里取 <a> 文本（出演者/ジャンル 是逐个 <a>，纯文本会粘在一起）。"""
    pattern = re.compile(
        r'<p class="mb-1">\s*<span class="font-weight-bold mr-3">' + re.escape(label) + r"[：:]?\s*</span>(.*?)</p>",
        re.S,
    )
    match = pattern.search(html or "")
    if not match:
        return []
    names = [re.sub(r"<[^>]+>", "", item).strip() for item in re.findall(r"<a[^>]*>(.*?)</a>", match.group(1), re.S)]
    return [name for name in names if name]


def parse_release(value: Any) -> str:
    """ISO 日期取 UTC 日（与站内展示一致），返回 YYYY-MM-DD。"""
    text = str(value or "").strip()
    if match := re.match(r"^(\d{4})-(\d{2})-(\d{2})", text):
        return match.group(1) + "-" + match.group(2) + "-" + match.group(3)
    return ""


def parse_site_date(value: str) -> str:
    """解析站内 '17 Feb 2021' 形式日期，返回 YYYY-MM-DD。"""
    match = _SITE_DATE_RE.search(value or "")
    if not match:
        return ""
    day, month_name, year = match.groups()
    month = _MONTHS.get(month_name.lower())
    if not month:
        return ""
    try:
        return datetime(int(year), month, int(day)).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def parse_runtime(value: Any) -> str:
    if isinstance(value, int) and value > 0:
        return str(value)
    match = re.search(r"(\d+)", str(value or ""))
    return match.group(1) if match else ""


def split_cast_name(name: str) -> tuple[str, str]:
    """'水咲ローラ（滝澤ローラ）' -> ('水咲ローラ', '滝澤ローラ')。"""
    text = str(name or "").strip()
    if not text:
        return "", ""
    match = re.match(r"^([^（(]+)[（(]([^）)]+)[）)]", text)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    return text, ""


def cast_names(raw_casts: list[dict]) -> tuple[list[str], list[str]]:
    """返回 (主演名单, 含别名的全名单)，均由日文名优先。"""
    main_names: list[str] = []
    all_names: list[str] = []
    for cast in raw_casts or []:
        if not isinstance(cast, dict):
            continue
        raw = str(cast.get("jpName") or cast.get("name") or "").strip()
        main, alias = split_cast_name(raw)
        for name in (main, alias):
            if name and name not in all_names:
                all_names.append(name)
        if main and main not in main_names:
            main_names.append(main)
    return main_names, all_names


def clean_title(raw_title: str, number: str, actor_names: list[str]) -> str:
    """去掉标题里的番号前缀与结尾拼接的演员名。"""
    title = str(raw_title or "").strip()
    if not title:
        return ""
    pattern = re.compile(rf"^\s*{re.escape(number)}\s*[-_ ]?\s*", re.IGNORECASE)
    title = pattern.sub("", title)

    stripped = True
    while stripped and title:
        stripped = False
        for name in actor_names:
            if name and title.endswith(name):
                title = title[: -len(name)].rstrip(" 　/、,，・-")
                stripped = True
    return title.strip()


def build_image_urls(content_id: str) -> dict[str, str]:
    """按 contentId 拼站点图片地址（已验证 200 且尺寸 800x538 / 360x512）。"""
    if not content_id:
        return {"thumb": "", "poster": ""}
    base = f"https://images.javtrailers.com/digital/video/{content_id}/{content_id}"
    return {"thumb": f"{base}pl.w800.webp", "poster": f"{base}ps.w360.webp"}


def pick_trailer(video: dict) -> str:
    """只收可直接下载的 mp4 预告片。

    实测新片常见 HLS（trailer/trailerG 都是 .m3u8），MDCx 的 trailer 字段是给
    NFO 与下载用的直链，收到 m3u8 会下失败，所以统一过滤成空。
    """
    for key in ("trailer", "trailerG"):
        url = str(video.get(key) or "").strip()
        if url and url.lower().split("?")[0].endswith(".mp4"):
            return url
    return ""


def extrafanart_from_gallery(gallery: list[str]) -> list[str]:
    """把 DMM 120px 缩略图地址改成 800px 大图地址（`-1.jpg` -> `jp-1.jpg`）。

    站点 payload 的 gallery 是 https://pics.dmm.co.jp/digital/video/{cid}/{cid}-N.jpg，
    实测该地址只有 120x90；同目录 `{cid}jp-N.jpg` 才是 800px 大图。
    """
    urls: list[str] = []
    for url in gallery or []:
        if not isinstance(url, str):
            continue
        candidate = _GALLERY_RESAMPLE_RE.sub(r"jp-\1.jpg", url)
        if candidate and candidate not in urls:
            urls.append(candidate)
    return urls


@dataclass
class JavtrailersContext(Context):
    """单番号刮削过程中的临时状态。"""

    content_id: str = ""
    normalized: str = ""
    search_hit: dict = field(default_factory=dict)


class JavtrailersCrawler(BaseCrawler):
    @classmethod
    @override
    def site(cls) -> Website:
        return Website.JAVTRAILERS

    @classmethod
    @override
    def base_url_(cls) -> str:
        return BASE_URL

    @override
    def new_context(self, input: CrawlerInput) -> JavtrailersContext:
        normalized = normalize_number(input.number)
        return JavtrailersContext(input=input, normalized=normalized)

    @override
    async def _generate_search_url(self, ctx: JavtrailersContext) -> str:
        return f"{self.base_url}/ja/search/{quote(ctx.normalized, safe='')}"

    @override
    async def _parse_search_page(self, ctx: JavtrailersContext, html: Selector, search_url: str) -> str | None:
        raw = html.get()
        block = search_block(raw)
        if block is not None:
            hits = [hit for hit in (block.get("hits") or []) if isinstance(hit, dict)]
            ctx.debug(f"搜索结果 {len(hits)} 条，totalHits={block.get('totalHits')}")
            exact = self._pick_exact(hits, ctx.normalized)
            if exact is None:
                raise CrawlerNotFound(f"搜索结果未精确命中番号 {ctx.normalized}")
            ctx.search_hit = exact
            content_id = str(exact.get("contentId") or "").strip()
            if not content_id:
                raise CrawlerNotFound(f"命中记录缺少 contentId: {exact.get('dvdId')}")
            ctx.content_id = content_id
            return f"{self.base_url}/ja/video/{content_id}"

        # payload 缺失时的 HTML 兜底
        ctx.debug("未找到 __NUXT_DATA__，改用 HTML 解析搜索结果")
        for href, title in _CARD_LINK_RE.findall(raw or ""):
            if normalize_number(str(title).split(" ")[0]) == ctx.normalized:
                content_id = href.rsplit("/", 1)[-1]
                ctx.content_id = content_id
                return f"{self.base_url}{href}"
        raise CrawlerNotFound(f"HTML 搜索结果未命中番号 {ctx.normalized}")

    @staticmethod
    def _pick_exact(hits: list[dict], expected: str) -> dict | None:
        for hit in hits:
            if normalize_number(str(hit.get("dvdId") or "")) == expected:
                return hit
        return None

    @override
    async def _parse_detail_page(self, ctx: JavtrailersContext, html: Selector, detail_url: str) -> CrawlerData | None:
        raw = html.get()
        video = video_block(raw)
        if video is not None:
            data = self._from_payload(ctx, video, detail_url)
            if data is not None:
                return data
        ctx.debug("未找到视频数据块，改用 HTML 解析详情页")
        return self._from_html(ctx, raw, detail_url)

    def _from_payload(self, ctx: JavtrailersContext, video: dict, detail_url: str) -> CrawlerData | None:
        number = normalize_number(str(video.get("dvdId") or ""))
        if number and number != ctx.normalized:
            raise CrawlerNotFound(f"详情页番号不匹配: 期望 {ctx.normalized} 实际 {number}")

        content_id = str(video.get("contentId") or ctx.content_id or "").strip()
        casts, all_casts = cast_names(video.get("casts") or [])
        raw_title = str(video.get("jpTitle") or video.get("title") or "")
        title = clean_title(raw_title, number or ctx.normalized, casts)
        if not title:
            return None

        release = parse_release(video.get("releaseDate"))
        series = video.get("series") or {}
        series_name = ""
        if isinstance(series, dict):
            series_name = str(series.get("jpName") or series.get("name") or "").strip()

        studio = video.get("studio") or {}
        studio_name = str(studio.get("jpName") or studio.get("name") or "").strip() if isinstance(studio, dict) else ""

        tags = [
            str(cat.get("jpName") or cat.get("name") or "").strip()
            for cat in (video.get("categories") or [])
            if isinstance(cat, dict)
        ]
        tags = [tag for tag in tags if tag]

        director = str(video.get("jpDirector") or video.get("director") or "").strip()
        images = build_image_urls(content_id)
        trailer = pick_trailer(video)
        gallery = extrafanart_from_gallery(video.get("gallery") or [])

        return CrawlerData(
            number=number or ctx.normalized,
            title=title,
            originaltitle=title,
            actors=casts,
            all_actors=all_casts or casts,
            directors=[director] if director else [],
            studio=studio_name,
            publisher=studio_name,
            series=series_name if series_name else NOT_SUPPORT,
            release=release,
            year=release[:4] if release else "",
            runtime=parse_runtime(video.get("duration")),
            tags=tags,
            thumb=images["thumb"],
            poster=images["poster"],
            extrafanart=gallery,
            trailer=trailer,
            image_download=bool(images["thumb"] or images["poster"]),
            mosaic="有码",
            external_id=detail_url,
        )

    def _from_html(self, ctx: JavtrailersContext, raw: str, detail_url: str) -> CrawlerData | None:
        page_title, fields = html_info(raw)
        dvd_id = fields.get("DVD ID", "")
        number = normalize_number(dvd_id) or ctx.normalized
        if number != ctx.normalized:
            raise CrawlerNotFound(f"HTML 详情页番号不匹配: 期望 {ctx.normalized} 实际 {number}")

        content_id = str(fields.get("品番") or ctx.content_id or "").strip().lower()
        images = build_image_urls(content_id)

        casts = html_field_links(raw, "出演者")
        if not casts:
            casts = [name.strip() for name in fields.get("出演者", "").split() if name.strip()]
        title = clean_title(page_title, number, casts)
        if not title:
            return None

        release = parse_site_date(fields.get("商品発売日", ""))
        studio_name = fields.get("メーカー", "").strip()
        series_name = fields.get("シリーズ", "-").strip()
        if series_name in {"", "-", "―"}:
            series_name = ""
        tags = html_field_links(raw, "ジャンル")
        if not tags:
            tags = [tag for tag in re.split(r"[、,，/]", fields.get("ジャンル", "")) if tag.strip()]
        director = fields.get("監督", "").strip()
        trailer_match = _TRAILER_RE.search(raw)

        return CrawlerData(
            number=number,
            title=title,
            originaltitle=title,
            actors=casts,
            all_actors=casts,
            directors=[director] if director else [],
            studio=studio_name,
            publisher=studio_name,
            series=series_name if series_name else NOT_SUPPORT,
            release=release,
            year=release[:4] if release else "",
            runtime=parse_runtime(fields.get("収録時間", "")),
            tags=tags,
            thumb=images["thumb"],
            poster=images["poster"],
            extrafanart=[],
            trailer=trailer_match.group(1) if trailer_match else "",
            image_download=bool(images["thumb"] or images["poster"]),
            mosaic="有码",
            external_id=detail_url,
        )

    @override
    async def post_process(self, ctx: JavtrailersContext, res):
        """剧照是派生地址（`-N.jpg` -> `jp-N.jpg`），只抽查第一张，失败就整体丢弃。"""
        arts = list(getattr(res, "extrafanart", None) or [])
        if arts:
            from mdcx.base.web import check_url

            if not await check_url(arts[0]):
                ctx.debug(f"剧照不可用，已丢弃 {len(arts)} 条: {arts[0]}")
                res.extrafanart = []
        if not res.image_download:
            res.image_download = bool(res.poster or res.thumb)
        return res
