import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Switch
from mdcx.models.enums import FileMode
from mdcx.models.flags import Flags
from mdcx.models.types import CrawlersResult, FileInfo, OtherInfo


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrency", [1, 3])
@pytest.mark.parametrize(
    "early,index",
    [("held", 0), ("held", 1), ("held", 3), ("garbage", 0), ("garbage", 1), ("garbage_file", 1), ("normal", -1)],
)
async def test_rest_windows_finish_with_early_returns(monkeypatch, tmp_path, concurrency, early, index):
    from mdcx.core import scraper as module

    Flags.reset()
    monkeypatch.setattr(module.signal, "stop", False)
    for field, value in {
        "main_mode": 1,
        "thread_time": 0,
        "thread_number": concurrency,
        "switch_on": [Switch.REST_SCRAPE],
        "rest_count": 3,
        "garbage_enabled": early == "garbage_file",
        "scrape_softlink_path": False,
        "emby_on": [],
        "actor_photo_kodi_auto": False,
        "evaluation_suffix_words": "good",
    }.items():
        monkeypatch.setattr(module.manager.config, field, value)
    monkeypatch.setattr(Flags, "rest_time_convert", 2)
    paths = [tmp_path / f"TEST-{i:03}.mp4" for i in range(7)]
    if early == "held":
        paths[index] = tmp_path / f"TEST-{index:03}-good odd.mp4"
    for path in paths:
        path.write_bytes(b"offline temporary media")
    early_path = paths[index] if index >= 0 else None
    monkeypatch.setattr(module, "_is_garbage_directory", lambda path: early == "garbage" and path == tmp_path / "trash")
    if early == "garbage":
        (tmp_path / "trash").mkdir()
        paths[index] = tmp_path / "trash" / paths[index].name
        paths[index].write_bytes(b"offline temporary media")
        early_path = paths[index]
    monkeypatch.setattr(module, "_process_garbage_file", lambda path, **kwargs: path == early_path)
    original = {p: p.read_bytes() for p in paths}
    before = set(tmp_path.rglob("*"))
    now = 1000.0
    real_sleep = asyncio.sleep
    starts, rests, logs = [], [], []

    async def sleep(seconds):
        nonlocal now
        now += seconds
        await real_sleep(0)

    def log(message):
        logs.append(message)
        if "⏸ 休息" in message:
            rests.append((Flags.scrape_starting, Flags.scrape_done))

    async def info(path):
        starts.append((path, Flags.rest_now_begin_count, Flags.sleep_end.is_set()))
        await real_sleep(0)
        value = FileInfo.empty()
        value.file_path, value.folder_path = path, path.parent
        value.number, value.file_show_name = path.stem, path.name
        value.file_show_path = path
        return value

    async def process(self, value, _mode):
        data = CrawlersResult.empty()
        data.number = value.number
        return data, OtherInfo.empty()

    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module.asyncio, "sleep", sleep)
    monkeypatch.setattr(module.signal, "show_log_text", log)
    monkeypatch.setattr(module.signal, "show_traceback_log", Mock())
    monkeypatch.setattr(module.signal, "show_net_info", Mock())
    monkeypatch.setattr(module.signal, "show_list_name", Mock())
    monkeypatch.setattr(module, "get_file_info_v2", info)
    monkeypatch.setattr(module.Scraper, "_process_one_file", process)
    monkeypatch.setattr(module, "save_success_list", AsyncMock())
    monkeypatch.setattr(module, "_clean_empty_fodlers", AsyncMock())
    monkeypatch.setattr(
        module,
        "get_movie_path_setting",
        lambda *args, **kwargs: SimpleNamespace(movie_path=tmp_path, movie_paths=[tmp_path], ignore_dirs=[]),
    )
    scraper = module.Scraper(Mock())
    try:
        await asyncio.wait_for(scraper._run(FileMode.Default, paths), timeout=1)
        assert scraper._quality_completed_attempts == len(paths)
        assert Flags.scrape_done == Flags.scrape_processed == len(paths)
        assert rests == [(3, 3), (6, 6)]
        assert all(is_set for _, _, is_set in starts)
        assert all(base == (paths.index(path) // 3) * 3 for path, base, _ in starts)
        if early == "held":
            assert Flags.remain_list == [early_path]
            assert scraper._evaluation_held == {early_path: ("odd",)}
            assert any("评价后缀待检查（留原地）" in line for line in logs)
            assert not any(path == early_path for path, _, _ in starts)
        else:
            assert Flags.remain_list == []
        assert set(tmp_path.rglob("*")) == before
        assert {p: p.read_bytes() for p in paths} == original
    finally:
        Flags.reset()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["metadata", "garbage"])
async def test_uncaught_setup_error_aborts_batch_instead_of_waiting(monkeypatch, tmp_path, failure):
    from mdcx.core import scraper as module

    Flags.reset()
    monkeypatch.setattr(module.signal, "stop", False)
    for key, value in {
        "main_mode": 1,
        "thread_time": 0,
        "rest_count": 1,
        "switch_on": [Switch.REST_SCRAPE],
        "garbage_enabled": failure == "garbage",
        "evaluation_suffix_words": "good",
    }.items():
        monkeypatch.setattr(module.manager.config, key, value)
    paths = [tmp_path / f"TEST-{i:03}.mp4" for i in range(3)]
    Flags.total_count = len(paths)
    Flags.remain_list = paths.copy()
    error = RuntimeError("offline setup failure")
    monkeypatch.setattr(module, "_is_garbage_directory", lambda path: False)
    monkeypatch.setattr(module, "get_movie_path_setting", lambda: SimpleNamespace(movie_paths=[tmp_path]))
    monkeypatch.setattr(module, "_process_garbage_file", Mock(side_effect=error))
    monkeypatch.setattr(module, "get_file_info_v2", AsyncMock(side_effect=error))
    scraper = module.Scraper(Mock())
    try:
        with pytest.raises(RuntimeError, match="offline setup failure"):
            await asyncio.wait_for(scraper._run_tasks_with_limit(paths, len(paths), 3), timeout=1)
        assert Flags.remain_list == paths
    finally:
        Flags.reset()
