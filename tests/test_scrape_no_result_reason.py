from mdcx.config.enums import FixedScrapingType
from mdcx.core.scrape_quality import (
    error_summary,
    no_result_summary,
    record_no_result,
)
from mdcx.models.crawl_status import CrawlIssue, CrawlStatus, SiteReport
from mdcx.models.log_buffer import LogBuffer


def _report(site: str, status: CrawlStatus, reason: str) -> SiteReport:
    return SiteReport(site, [CrawlIssue(status, reason)])


def test_no_result_summary_has_number_type_and_site():
    reports = [
        _report(
            "theporndb",
            CrawlStatus.NOT_FOUND,
            "scenes: 未找到匹配的内容: https://api.theporndb.net/scenes?parse=legalporno%202026-04-21",
        )
    ]
    text = no_result_summary("Legalporno.26.04.21", FixedScrapingType.OUMEI, reports)

    assert text.startswith("未刮削到数据：Legalporno.26.04.21")
    assert "欧美" in text
    assert "theporndb" in text
    assert "未找到匹配的内容" in text
    assert "[URL]" in text
    assert "http" not in text


def test_no_result_summary_keeps_one_line_per_site():
    reports = [
        _report("theporndb", CrawlStatus.NOT_FOUND, "GET https://api.example/hash 失败: HTTP 404"),
        _report("theporndb", CrawlStatus.NOT_FOUND, "scenes: 未找到匹配的内容: https://api.example/s"),
        _report("javdb", CrawlStatus.REQUEST_ERROR, "搜索请求超时"),
    ]
    text = no_result_summary("X-001", FixedScrapingType.OUMEI, reports)

    assert text.count("theporndb:") == 1
    # 保留信息量最大的那条（搜索结论比 404 更有用）
    assert "未找到匹配的内容" in text
    assert "javdb: 请求错误 (搜索请求超时)" in text


def test_error_summary_excludes_not_found_by_default():
    reports = [_report("theporndb", CrawlStatus.NOT_FOUND, "未找到匹配的内容: https://api.example/x")]

    assert error_summary(reports) == ""
    assert "theporndb" in error_summary(reports, include_not_found=True)


def test_url_sanitize_stops_at_chinese_semicolon():
    reason = "scenes: 未找到匹配的内容: https://api.example/a；movies: 未找到匹配的内容: https://api.example/b"
    text = no_result_summary("X-001", FixedScrapingType.OUMEI, [_report("theporndb", CrawlStatus.NOT_FOUND, reason)])

    assert "movies" in text
    assert "http" not in text


def test_no_reports_uses_fallback_text():
    text = no_result_summary("X-001", FixedScrapingType.YOUMA, [])

    assert "未尝试任何来源" in text


def test_summary_is_truncated_to_limit():
    reports = [_report(f"site{i}", CrawlStatus.NOT_FOUND, "x" * 200) for i in range(5)]
    text = no_result_summary("X-001", FixedScrapingType.YOUMA, reports)

    assert len(text) <= 300
    assert text.endswith("…")


def test_record_no_result_writes_both_buffers():
    LogBuffer.error().clear()
    LogBuffer.log().clear()
    try:
        reports = [_report("theporndb", CrawlStatus.NOT_FOUND, "未找到匹配的内容: https://api.example/x")]
        text = record_no_result("X-001", FixedScrapingType.OUMEI, reports)

        assert "未刮削到数据" in text
        assert text in LogBuffer.error().get()
        assert "🔴" in LogBuffer.log().get()
        assert "未刮削到数据" in LogBuffer.log().get()
    finally:
        LogBuffer.error().clear()
        LogBuffer.log().clear()


def test_record_no_result_keeps_existing_error_text():
    LogBuffer.error().clear()
    LogBuffer.log().clear()
    try:
        LogBuffer.error().write("nfo文件不存在")
        record_no_result("X-001", FixedScrapingType.OUMEI, [])

        buffered = LogBuffer.error().get()
        assert "nfo文件不存在" in buffered
        assert "未刮削到数据" in buffered
    finally:
        LogBuffer.error().clear()
        LogBuffer.log().clear()
