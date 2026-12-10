"""独立化护栏：运行时不再指向或依赖上游仓库。

允许 README 与说明页保留上游致谢链接；这里只拦「运行时资源仓库 / 上游下载入口」回潮。
"""

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_consts_has_no_upstream_resources():
    text = (ROOT / "mdcx/consts.py").read_text(encoding="utf-8")
    assert "GITHUB_RESOURCES" not in text
    assert "Marcus515J" not in text
    assert "Alan1007875994/mdcx-K4nM1n9" in text


def test_main_window_has_no_resource_entry_handlers():
    text = (ROOT / "mdcx/controllers/main_window/init.py").read_text(encoding="utf-8")
    assert "GITHUB_RESOURCES" not in text
    for name in (
        "label_download_actor_zip",
        "label_download_sub_zip",
        "label_download_mark_zip",
        "label_download_actor_db",
    ):
        assert name not in text


def test_ui_has_no_resource_entry_widgets():
    root = ET.parse(ROOT / "mdcx/views/MDCx.ui").getroot()
    for name in (
        "label_download_actor_zip",
        "label_download_sub_zip",
        "label_download_mark_zip",
        "label_download_actor_db",
    ):
        assert root.find(f'.//*[@name="{name}"]') is None, name


def test_about_has_no_upstream_download_entries():
    root = ET.parse(ROOT / "mdcx/views/MDCx.ui").getroot()
    node = root.find('.//widget[@name="textBrowser_about"]/property[@name="html"]/string')
    assert node is not None
    text = node.text or ""
    assert "mdcx-resources" not in text
    assert "Marcus515J/mdcx/releases" not in text
    assert "点击下载头像包" not in text
    assert "点击下载字幕包" not in text
    assert "点击下载水印图片包" not in text
    assert "点击下载演员数据库" not in text
    # 致谢链必须保留
    assert "Marcus515J/mdcx" in text
    assert "Hazard804/mdcx" in text
    assert "sqzw-x/mdcx" in text
