# 开发

本仓库是 mdcx 开源项目的独立维护分支，上游来源与致谢见 [README](README.md)。本文件只写本分支的开发、验证与发布流程。

## 环境准备

### 依赖

* Python 3.13.4 或更新版本
* [uv](https://docs.astral.sh/uv/getting-started/installation/)

### clone

```bash
git clone https://github.com/Alan1007875994/mdcx-K4nM1n9.git
cd mdcx-K4nM1n9
uv sync --locked --python 3.13 --dev
uv run pre-commit install
uv pip install -e .
```

## Run

启动 qt 版本

```bash
uv run main.py
```

## Test

Python 侧使用 pytest。先安装 FFmpeg（需包含 ffmpeg 和 ffprobe，并加入 PATH），视频测试会生成临时视频验证元数据读取。

```bash
QT_QPA_PLATFORM=offscreen uv run --locked pytest -q
```

开发中只跑与改动相关的测试；合并前与发版前跑一次全量。本机没有 ffmpeg、访问不了外站或没有本机模型时，相关用例会失败或跳过，属于环境差异，需在汇报中如实区分；CI 在干净环境跑同一套代码。

## 代码风格

```bash
uv run --locked ruff format --check .
uv run --locked ruff check .
```

CI 在向 master 推送，以及以 master 为目标的 PR 新建、更新、重新打开时，运行代码格式、静态检查与完整 pytest 测试。

## 界面修改

* `mdcx/views/MDCx.ui` 是主窗口唯一源文件，`mdcx/views/posterCutTool.ui` 是图片裁剪窗口，可用 Qt Designer 或 Qt Creator 编辑。
* 修改后运行 `sh scripts/pyuic.sh` 生成 `MDCx.py` 与 `posterCutTool.py`，**不要直接手改生成文件**。
* 生成后必须跑界面完整性自检，并对改动页截图复核：

```bash
python scripts/ui_integrity_check.py
```

* 说明页/教程里的界面术语由 `tests/test_ui_terms.py` 对照 `.ui` 与 controllers 校验，改文案后同步跑该测试。
* 控件初始化与信号绑定在 `mdcx/controllers/main_window/` 下按模块维护。

## 版本与正式发布

本分支的正式版本为 `vMAJOR.MINOR.PATCH`：不兼容变更升第一位，兼容新增功能升第二位，修复升第三位。

```bash
uv run bump --part patch --dry-run
uv run bump --part minor
uv run bump --version v1.2.0
```

递增工具同步 `mdcx/consts.py`、`pyproject.toml` 和 `uv.lock` 的项目版本；不修改依赖版本或用户配置。再更新 `changelog.md` 的首行和内容（首行必须是 `# MDCx vX.Y.Z`），提交、完成 CI 后，在该提交上创建和推送一致的正式版本标签。

```bash
uv run --locked python scripts/check_release_version.py v1.1.0
uv run --locked python scripts/build.py --version v1.1.0 --debug
```

发布用 `.github/workflows/build-windows.yml`（手动触发，仅 Windows）：校验版本与 fork 谱系、跑定向测试、构建、生成 SHA256、建 Release。`--version` 必须与源码一致，标签必须带 `v` 前缀；Windows FileVersion/ProductVersion 为对应三段数字，固定 PE 版本为四段数字。

成品文件名为 `mdcx-K4nM1n9-vX.Y.Z-windows-x86_64.exe`，同时提供带版本号的 SHA256 清单。版本不一致会阻止发布。exe 只作为发布归档，日常验收在本地源码环境运行。

## 如何添加新配置项

1. 在 `mdcx/config/models.py` 的 `Config` 类或对应子模型（如 `TranslateConfig`）中添加配置字段及默认值，如需兼容旧配置可在 `mdcx/config/migrations.py` 中补充迁移规则
2. 通过 `from mdcx.config.manager import manager` 导入配置管理器，并通过 `manager.config.<key>`（或子模型属性）访问配置项
3. 按下一节所述在设置界面中添加对应的控件，修改 `mdcx/controllers/main_window/` 目录下的 `load_config.py` 及 `save_config.py`（或如 `llm_settings.py`、`file_cleanup_settings.py` 等独立设置模块）以实现 UI 绑定

## 如何修改图形界面

* `mdcx/views/MDCx.ui` 定义了主窗口，`mdcx/views/posterCutTool.ui` 是图片裁剪窗口，可使用 Qt Designer 或 Qt Creator 编辑
* 修改后运行 `sh scripts/pyuic.sh` 生成对应的 Python 代码（不要直接手改生成的 `MDCx.py`）
* 如需设置控件初始化或信号绑定，需修改 `mdcx/controllers/main_window/init.py` 中的 `Init_Ui` 或对应的独立设置控制器模块
* 主窗口事件处理函数分布在 `mdcx/controllers/main_window/main_window.py`、`mdcx/controllers/main_window/handlers.py` 及同目录下的专题模块中

## 代码结构说明

```bash
mdcx
├── mdcx # 源代码目录
│   ├── base # 基础网络、翻译、文件与视频处理
│   ├── config # 配置模型、迁移、资源与管理器
│   ├── controllers # Qt UI 控制器
│   │   └── main_window
│   ├── core # 核心刮削、翻译、NFO 与文件整理流程
│   ├── crawlers # 各网站爬虫与新版解析框架
│   ├── models # 枚举、标志位与数据类型定义
│   ├── tools # 演员头像、Emby/Jellyfin 维基补全等附属工具
│   ├── utils # 通用工具函数
│   └── views # Qt UI 定义 (.ui) 与生成代码 (.py)
├── scripts # 开发/构建脚本
│   ├── build.py # 构建桌面应用包
│   ├── bump.py # 同步递增项目版本号
│   ├── changelog.py # 生成变更日志模板
│   ├── check_release_version.py # 校验发布版本号一致性
│   └── pyuic.sh # 从 Qt UI 生成 Python 代码
└── tests # 测试
```