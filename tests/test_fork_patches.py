"""本 fork 定制补丁的回归测试。"""

import pytest

from mdcx import consts
from mdcx.base.translate import _llm_translate
from mdcx.config.models import Config, TranslateConfig


def test_releases_point_to_fork():
    assert consts.GITHUB_REPO.endswith("/mdcx-K4nM1n9")
    assert "/mdcx-K4nM1n9/releases" in consts.GITHUB_RELEASES_URL
    assert "/mdcx-K4nM1n9/releases/latest" in consts.GITHUB_RELEASES_API_LATEST


@pytest.mark.asyncio
async def test_actor_constraints_go_to_system_not_user(monkeypatch):
    """人名约束必须在 system_prompt，不能留在 user_prompt 被小模型当正文翻出来。"""
    captured = {}

    class FakeClient:
        async def ask(self, *, model, system_prompt, user_prompt, **kwargs):
            captured["system"] = system_prompt
            captured["user"] = user_prompt
            return "译文"

    cfg = Config(translate_config=TranslateConfig(llm_url="http://127.0.0.1:8080/v1"))
    monkeypatch.setattr("mdcx.base.translate.manager.config", cfg)

    class Computed:
        llm_client = FakeClient()

    class Ctx:
        async def __aenter__(self):
            return Computed()

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr("mdcx.base.translate.manager.acquire_computed", lambda: Ctx())
    out = await _llm_translate(
        "原文",
        "请把{content}翻成{lang}",
        details=None,
        actor_constraints={"葵つかさ": "葵司"},
    )
    assert out == "译文"
    assert "葵つかさ -> 葵司" in captured["system"]
    assert "约束" not in captured["user"]
    assert "葵つかさ -> 葵司" not in captured["user"]
