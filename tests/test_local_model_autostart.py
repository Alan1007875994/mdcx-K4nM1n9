from types import SimpleNamespace

from mdcx.config.models import TranslateConfig
from mdcx.controllers.main_window.local_model_settings import LocalModelController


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
    ui = SimpleNamespace(
        label_hymt2_status=_Status(),
        checkBox_hymt2_autostart=_Checkbox(checked),
    )
    ctrl = SimpleNamespace(
        closed=False,
        busy="",
        ui=ui,
        autostarted=False,
        paths=lambda: (server, model),
        start=lambda: started.append(True),
    )
    return ctrl, started


def _valid_paths(tmp_path):
    server = tmp_path / "llama-server.exe"
    model = tmp_path / "m.gguf"
    server.write_text("x", encoding="utf-8")
    model.write_text("x", encoding="utf-8")
    return str(server), str(model)


def test_config_autostart_defaults_on():
    assert TranslateConfig().local_model_autostart is True


def test_autostart_off_does_not_start(tmp_path):
    server, model = _valid_paths(tmp_path)
    ctrl, started = _controller(False, server, model)
    LocalModelController.autostart(ctrl)
    assert started == []
    assert "关闭" in ctrl.ui.label_hymt2_status.text


def test_autostart_missing_paths_does_not_start():
    ctrl, started = _controller(True, "", "")
    LocalModelController.autostart(ctrl)
    assert started == []


def test_autostart_nonexistent_paths_does_not_start(tmp_path):
    ctrl, started = _controller(True, str(tmp_path / "no.exe"), str(tmp_path / "no.gguf"))
    LocalModelController.autostart(ctrl)
    assert started == []


def test_autostart_valid_paths_starts(tmp_path):
    server, model = _valid_paths(tmp_path)
    ctrl, started = _controller(True, server, model)
    LocalModelController.autostart(ctrl)
    assert started == [True]
    assert ctrl.autostarted is True


def test_autostart_skips_while_busy(tmp_path):
    server, model = _valid_paths(tmp_path)
    ctrl, started = _controller(True, server, model)
    ctrl.busy = "find"
    LocalModelController.autostart(ctrl)
    assert started == []
