"""演员头像补全只逐条记录真正发生写操作的演员。"""

from pathlib import Path

import pytest

from mdcx.config.manager import manager
from mdcx.models.flags import Flags
from mdcx.signals import signal
from mdcx.tools import emby_actor_image


@pytest.fixture(autouse=True)
def reset_stop_flags():
    Flags.stop_requested = False
    signal.stop = False
    yield
    Flags.stop_requested = False
    signal.stop = False


@pytest.mark.asyncio
async def test_actor_photo_log_only_reports_actual_updates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    pic = tmp_path / "丙.png"
    pic.write_bytes(b"\x89PNG\r\n\x1a\n")
    pic2 = tmp_path / "丁.png"
    pic2.write_bytes(b"\x89PNG\r\n\x1a\n")

    actors = [
        {"Name": "甲", "Id": "1", "ImageTags": {"Primary": "tag"}},  # 保留原图
        {"Name": "乙", "Id": "2"},  # 没有找到头像
        {"Name": "丙", "Id": "3"},  # 上传成功
        {"Name": "丁", "Id": "4"},  # 上传失败
        {"Name": "戊 己", "Id": "5"},  # 名字带空格，跳过
    ]
    gfriends = {"丙.png": pic, "丁.png": pic2}

    logs: list[str] = []
    monkeypatch.setattr(manager.config, "server_type", "emby")
    monkeypatch.setattr(manager.config, "emby_on", [])
    monkeypatch.setattr(emby_actor_image.resources, "u", lambda _: tmp_path)
    monkeypatch.setattr(emby_actor_image.resources, "get_actor_data", lambda name: {"has_name": False, "jp": name})
    monkeypatch.setattr(emby_actor_image, "cut_pic", lambda path: None)

    async def fake_isfile(_path):
        return True

    async def fake_upload(_url: str, path: Path) -> tuple[bool, str]:
        if path.name.startswith("丁"):
            return False, "模拟上传失败"
        return True, ""

    monkeypatch.setattr(emby_actor_image.aiofiles.os.path, "isfile", fake_isfile)
    monkeypatch.setattr(emby_actor_image, "_upload_actor_photo", fake_upload)
    monkeypatch.setattr(emby_actor_image.signal, "show_log_text", logs.append)

    await emby_actor_image._update_emby_actor_photo_execute(actors, gfriends)

    detail = [line for line in logs if "%" in line]
    assert len(detail) == 2, logs
    assert any("头像更新成功" in line and "丙" in line for line in detail)
    assert any("头像上传失败" in line and "丁" in line and "模拟上传失败" in line for line in detail)
    assert not any("没有找到头像" in line for line in logs)
    assert not any("已有头像" in line for line in logs)
    assert any("成功: 1（更新 1 / 保留原图 1）失败: 2 跳过: 1" in line for line in logs)
