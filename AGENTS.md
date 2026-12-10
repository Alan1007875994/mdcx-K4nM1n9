# AGENTS.md（本分支执行规则）

> 本仓库源自 mdcx 开源项目，上游沿袭与致谢见 [README](README.md)；本文件只写本分支的开工、验证与交付规则。
> 优先级：Camden 当前明确指令 > 本文件 > 交接说明/任务书。

## 项目是什么

MDCx 是整理本地影片、获取元数据和图片、生成 NFO，并支持文件清理及大模型翻译的桌面工具。本仓库是独立维护的 fork，保留 LICENSE、上游署名和来源；版本线与应用名独立（`mdcx-K4nM1n9`，v1.x），规则以本仓库当前文档为准。

## 怎么启动

- 需要 Python ≥3.13.4 和 uv。环境准备以 [CONTRIBUTING.md](CONTRIBUTING.md) 为准；视频测试还需要 PATH 中有 ffmpeg 和 ffprobe。
- 本机源码目录：`I:\MDCx工具\MDCx-Build_project`（tarball 快照，**不是 git 仓库**；提交走 GitHub API / `I:\MDCx工具\_tools\ghops.py`，不要在这里 `git init`）。
- 运行：`uv run main.py`，或双击 `一键运行MDCx.bat`。
- 配置 `MDCx.config`、`config.json` 和运行数据 `userdata/` 随本机保留，不提交，不作为样本或旧资料打包。

## 怎么验证

- 格式与静态检查：`uv run --locked ruff format --check .`、`uv run --locked ruff check .`。
- 自动测试：`QT_QPA_PLATFORM=offscreen uv run --locked pytest -q`。开发中只跑相关测试；合并前、发版前跑一次全量。
- 说明页/教程里用「」括起的界面名称，必须能在 `mdcx/views/MDCx.ui` 或 controllers 中找到；对照测试为 `tests/test_ui_terms.py`。
- 改 `.ui` 后必须：① `sh scripts/pyuic.sh` 重新生成；② `python scripts/ui_integrity_check.py` 0 问题；③ 对改动页截图并逐张查看。整图缩略不算验过，并排元素要同结构、裁剪放大复验。
- 明确区分本机实测、CI 结果与尚未验证的部分；本机无 ffmpeg、外站不可达或没有本机模型时，相关失败按环境差异如实报告，不编造测试输入。

## 目录结构

- `mdcx/`：刮削、网络、配置、翻译和 Qt 控制器；`mdcx/views/` 放 `.ui` 与生成的 Python 文件。
- `resources/`：随软件分发的资源；`scripts/`：开发和构建脚本；`tests/`：自动测试；`docs/`：功能与开发说明。

## 本项目规定

- 仓库：独立 fork，可见性由 Camden 决定（当前 public）；所有 GitHub 操作显式指定 `--repo Alan1007875994/mdcx-K4nM1n9`，PR 目标也是本仓库，不发给上游。
- 合并方式：squash；PR 的 Code Quality 与 Tests 双绿后才可合并。未获 Camden 明确点头，不合并、不发版、不打标签。
- 任务与交接以 `交接说明.md`、`UI重构任务说明.md` 和 Camden 当次指令为准；过程细节写 daily/project 记忆，不重复塞进仓库。
- 真实配置、运行数据、样本、依赖和构建产物不提交；公开 Issue/PR 不写密钥、账号、节点名或内网路径。
- 删除前先备份或确认可恢复，逐项核对并发布精确清单；删除类操作须 Camden 明确说「确认删除」。
- `.ui` 是界面唯一源文件，不直接手改生成的 `.py`。
- 不部署到生产/外网，不外发，不在任务期间发中间版本。

## 已知限制

- 本机全量 pytest 存在环境类失败（缺少 ffmpeg、外站网络、本机模型）；同一代码在 CI 干净环境通过，汇报时分开写。
- 上游最后 2 个提交（javlibrary 修复与 v1.3.14 准备）未吸收；需要时再手工等价移植。
- 本机路径与 CI 不同（Windows 本地 vs ubuntu/windows-latest），绝对性能与路径相关结论以本机实测为准。