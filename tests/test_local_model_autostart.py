from types import SimpleNamespace

from mdcx.config.models import TranslateConfig
from mdcx.controllers.main_window.local_model_settings import LocalModelController
from mdcx.local_model import SCRAPE_SERVICE_READY


class _Status:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


class _Checkbox:
    def __init__(self, checked):
        self.checked = checked

    def isChecked(self):
        return self.checked


def _controller(checked, server="", model=""):
    started = []
    stopped = []
    ui = SimpleNamespace(
        label_hymt2_status=_Status(),
        checkBox_hymt2_autostart=_Checkbox(checked),
    )
    ctrl = SimpleNamespace(
        closed=False,
        busy="",
        ui=ui,
        autostarted=False,
        active_scrapes=0,
        pending_release=False,
        paths=lambda: (server, model),
        start=lambda: (started.append(True), SCRAPE_SERVICE_READY.clear()),
        _release_service=lambda: stopped.append(True),
    )
    return ctrl, started, stopped


def _valid_paths(tmp_path):
    server = tmp_path / "llama-server.exe"
    model = tmp_path / "m.gguf"
    server.write_text("x", encoding="utf-8")
    model.write_text("x", encoding="utf-8")
    return str(server), str(model)


def test_config_autostart_defaults_on():
    assert TranslateConfig().local_model_autostart is True


def test_scrape_start_off_does_not_start(tmp_path):
    server, model = _valid_paths(tmp_path)
    ctrl, started, _ = _controller(False, server, model)
    SCRAPE_SERVICE_READY.clear()
    LocalModelController.on_scrape_started(ctrl)
    assert started == []
    assert SCRAPE_SERVICE_READY.is_set()
    assert "关闭" in ctrl.ui.label_hymt2_status.text


def test_scrape_start_missing_paths_does_not_start():
    ctrl, started, _ = _controller(True, "", "")
    SCRAPE_SERVICE_READY.clear()
    LocalModelController.on_scrape_started(ctrl)
    assert started == []
    assert SCRAPE_SERVICE_READY.is_set()


def test_scrape_start_nonexistent_paths_does_not_start(tmp_path):
    ctrl, started, _ = _controller(True, str(tmp_path / "no.exe"), str(tmp_path / "no.gguf"))
    SCRAPE_SERVICE_READY.clear()
    LocalModelController.on_scrape_started(ctrl)
    assert started == []
    assert SCRAPE_SERVICE_READY.is_set()


def test_scrape_start_valid_paths_starts(tmp_path):
    server, model = _valid_paths(tmp_path)
    ctrl, started, _ = _controller(True, server, model)
    SCRAPE_SERVICE_READY.set()
    LocalModelController.on_scrape_started(ctrl)
    assert started == [True]
    assert ctrl.autostarted is True
    assert ctrl.active_scrapes == 1


def test_scrape_start_skips_while_busy(tmp_path):
    server, model = _valid_paths(tmp_path)
    ctrl, started, _ = _controller(True, server, model)
    ctrl.busy = "find"
    SCRAPE_SERVICE_READY.clear()
    LocalModelController.on_scrape_started(ctrl)
    assert started == []
    assert SCRAPE_SERVICE_READY.is_set()


def test_concurrent_scrapes_start_once():
    ctrl, started, _ = _controller(True)
    LocalModelController.on_scrape_started(ctrl)
    LocalModelController.on_scrape_started(ctrl)
    assert started == []
    assert ctrl.active_scrapes == 2


def test_scrape_finish_waits_for_other_scrapes():
    ctrl, started, stopped = _controller(True)
    LocalModelController.on_scrape_started(ctrl)
    LocalModelController.on_scrape_started(ctrl)
    LocalModelController.on_scrape_finished(ctrl)
    assert stopped == []
    assert ctrl.active_scrapes == 1


def test_scrape_finish_releases_when_last():
    ctrl, started, stopped = _controller(True)
    LocalModelController.on_scrape_started(ctrl)
    LocalModelController.on_scrape_finished(ctrl)
    assert stopped == [True]
    assert ctrl.active_scrapes == 0
    assert SCRAPE_SERVICE_READY.is_set()
