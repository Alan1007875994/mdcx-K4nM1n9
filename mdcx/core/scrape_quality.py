"""Quality decisions happen before translation, image downloads, output creation or moves."""

import re

from ..config.enums import FixedScrapingType, Website
from ..models.crawl_status import ERROR_STATUSES, CrawlStatus
from ..models.log_buffer import LogBuffer
from ..models.types import score_to_10
from .actor_quality import valid_actor_names, valid_suren_actor_names

REQUIRED_FIELDS = {
    FixedScrapingType.YOUMA: ("score", "outline", "actors", "thumb"),
    FixedScrapingType.WUMA: ("actors", "thumb"),
    FixedScrapingType.SUREN: ("actors", "thumb"),
    FixedScrapingType.FC2: ("thumb",),
}
FIELD_LABELS = {"score": "评分", "outline": "简介", "actors": "演员", "thumb": "封面"}
# 显式映射：不用 FixedScrapingType.names() 的 zip，避免枚举增删后静默错位
TYPE_LABELS = {
    FixedScrapingType.AUTO: "自动判断",
    FixedScrapingType.YOUMA: "有码",
    FixedScrapingType.WUMA: "无码",
    FixedScrapingType.SUREN: "素人",
    FixedScrapingType.FC2: "FC2",
    FixedScrapingType.OUMEI: "欧美",
    FixedScrapingType.GUOCHAN: "国产",
}
NO_RESULT_MAX_CHARS = 300


class QualityDeferred(Exception):
    pass


class QualityHeld(Exception):
    pass


def missing_required(result, scraping_type):
    missing = []
    for name in REQUIRED_FIELDS.get(scraping_type, ()):
        value = getattr(result, name, None)
        if name == "actors" and value:
            value = (
                valid_suren_actor_names(value) if scraping_type == FixedScrapingType.SUREN else valid_actor_names(value)
            )
        elif name == "score" and result:
            value = score_to_10(result.score, result.score_max)
        elif isinstance(value, str):
            value = value.strip()
        if not value:
            missing.append(name)
    return missing


async def retryable_sites(scraper, *, include_suren_missing_actors: bool = False, include_missing_actors: bool = False):
    sites = []
    for report in scraper.reports:
        suren_actor_missing = (
            include_suren_missing_actors
            and report.missing.get("actors") == CrawlStatus.MISSING
            and not (report.issues and all(i.status == CrawlStatus.SKIPPED for i in report.issues))
        )
        # Final actor absence is a movie-level failure, even if no single site
        # reported an actor parsing error (for example an empty source chain).
        if not report.has_quality_error and not suren_actor_missing and not include_missing_actors:
            continue
        if report.has_error and all(i.status == CrawlStatus.SKIPPED for i in report.issues):
            continue
        crawler = await scraper.crawler_provider.get(Website(report.site))
        if not getattr(crawler, "is_stopped", lambda: False)():
            sites.append(report.site)
    return sites


def _sanitize_reason(reason: object, *, limit: int = 160) -> str:
    """公开摘要只要原因，不要 URL 查询值或响应正文。"""
    text = str(reason or "")
    text = re.sub(r"https?://[^\s；]+", "[URL]", text)
    text = re.sub(r"(API Token[^:：]*[:：]).*", r"\1 [已隐藏]", text)
    text = text.split("input_value=", 1)[0]
    text = text.split("response=", 1)[0].split("响应正文", 1)[0]
    return text[:limit]


def error_summary(reports, *, include_not_found: bool = False):
    """逐站诊断摘要（已脱敏）。

    include_not_found 默认关闭，保持既有质量摘要行为；刮削阶段"没有任何数据"时打开，
    这样"未找到"也算一条可读结论。
    """
    statuses = ERROR_STATUSES | {CrawlStatus.NOT_FOUND} if include_not_found else ERROR_STATUSES
    lines = []
    for report in reports:
        for issue in report.issues:
            if issue.status not in statuses:
                continue
            lines.append(f"{report.site}: {issue.status} ({_sanitize_reason(issue.reason)})")
    return "；".join(dict.fromkeys(lines))


def no_result_summary(number, scraping_type, reports, *, max_chars: int = NO_RESULT_MAX_CHARS) -> str:
    """刮削阶段没有任何数据时的一句结论：番号 + 类型 + 各站原因（已脱敏）。

    同一站点可能有多条观测（hash 失败、搜索失败、最终汇总），只保留信息量最大的那条，
    避免一句话里出现三次 theporndb。
    """
    head = f"未刮削到数据：{number}"
    type_label = TYPE_LABELS.get(scraping_type) if scraping_type else ""
    if type_label:
        head += f"（{type_label}）"

    statuses = ERROR_STATUSES | {CrawlStatus.NOT_FOUND}
    selected: dict[str, tuple[CrawlStatus, str]] = {}
    for report in reports:
        for issue in report.issues:
            if issue.status not in statuses:
                continue
            reason = _sanitize_reason(issue.reason)
            current = selected.get(report.site)
            if current is None or len(reason) > len(current[1]):
                selected[report.site] = (issue.status, reason)

    parts = []
    for site, (status, reason) in selected.items():
        if status == CrawlStatus.NOT_FOUND:
            # "正常未收录"写在失败原因里容易误读，未收录只报原因
            parts.append(f"{site}: {reason or '未找到匹配的内容'}")
        else:
            parts.append(f"{site}: {status} ({reason})")
    detail = "；".join(parts) or "未尝试任何来源（请检查网站优先级设置）"

    text = f"{head}；{detail}"
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


def record_no_result(number, scraping_type, reports, *, max_chars: int = NO_RESULT_MAX_CHARS) -> str:
    """把"没刮到数据"的结论同时写进错误缓冲（失败清单）与普通日志，返回该文本。"""
    text = no_result_summary(number, scraping_type, reports, max_chars=max_chars)
    # 带换行：错误缓冲可能已有 nfo 缺失等提示，避免两段粘连
    LogBuffer.error().write("\n" + text)
    # 🔴 才会被 log_hub 判为 ERROR，⚪ 会被归到 INFO
    LogBuffer.log().write("\n 🔴 " + text)
    return text


def recovery_summary(number, before, after, reports, *, retried, held, extra_note=""):
    recovered = []
    if after:
        for name in FIELD_LABELS:
            new_value = getattr(after, name)
            old_value = getattr(before, name, None)
            source = next((v for k, v in after.field_sources.items() if k.value == name), "")
            old_source = next((v for k, v in before.field_sources.items() if k.value == name), "") if before else ""
            if new_value and (not old_value or old_source != source):
                recovered.append(f"{FIELD_LABELS[name]} ← {source or '未知来源'}")
    state = "批末重刮一次" if retried else "出错站已停，不重刮"
    disposition = "留原地，缺 " + "、".join(FIELD_LABELS[n] for n in held) if held else "字段齐，入库"
    details = "；".join(part for part in (extra_note, error_summary(reports)) if part)
    return f"{number}: {state}；补回 {'、'.join(recovered) or '无'}；{disposition}" + (
        f"；{details}" if details else ""
    )
