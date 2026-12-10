# mdcx-K4nM1n9

![python](https://img.shields.io/badge/Python-3.13-3776AB.svg?style=flat&logo=python&logoColor=white)

一个用于整理本地影片、抓取元数据与图片、生成 NFO，并支持大模型翻译的桌面工具的**独立维护分支**。

当前版本 **v1.1.1**，应用名与安装包名均为 `mdcx-K4nM1n9`。本分支单独发行、单独编号（v1.x），与上游的版本线相互独立。

> 普通使用者无需自行构建，请到本仓库的 [Releases](https://github.com/Alan1007875994/mdcx-K4nM1n9/releases) 页面下载 Windows 安装包；exe 作为发布归档，日常验收在本地源码环境运行。

## 上游项目与致谢

本项目是上游开源工作的**火种延续**，不是另起炉灶。沿袭链如下，向每一位上游开发者致意：

* [yoshiko2/Movie_Data_Capture](https://github.com/yoshiko2/Movie_Data_Capture)：CLI 工具，开源版本现已不活跃，新版本已闭源商业化。
* [moyy996/AVDC](https://github.com/moyy996/AVDC)：上述项目早期 Fork，以 PyQt 实现图形界面，已停止维护。
* @Hermit/MDCx：AVDC 的 Fork，一度由 [anyabc/something](https://github.com/anyabc/something/releases) 分发源码与可执行文件。
* 2023-11-3 @anyabc 销号删库，其最后分发版本为 20231014。
* [@sqzw-x/mdcx](https://github.com/sqzw-x/mdcx)：在其基础上大幅重构拆分，现已停止维护并归档。
* [@Hazard804/mdcx](https://github.com/Hazard804/mdcx)：Fork 自 sqzw-x/mdcx，继续维护并按日期编号发行。
* [@Marcus515J/mdcx](https://github.com/Marcus515J/mdcx)：继续在 Hazard804 基础上优化，改用 `v主版本.次版本.修订号` 编号（v1.3.x 版本线）；**本分支直接 fork 自该仓库**，其维护者与本分支先前向上的 PR 也一并致谢。

本分支继续在这条链上做本地化修补，**保留上游 LICENSE、署名与版本历史**；本分支自己的版本从 v1.0.0 起算，两者并行不混淆。

## 本分支的版本线

- 版本从 **v1.0.0** 起算，应用名与安装包名均为 `mdcx-K4nM1n9`，与上游 `v1.3.x` 区分。
- 软件显示、更新比较、发布标签、成品文件名与系统文件属性统一使用同一编号。
- 上游各阶段的版本历史保留在 [发布说明](changelog.md) 中，本分支的发行版本与其并列记录，不抹去来路。
- 当前版本 **v1.1.1**，完整变更见 [发布说明](changelog.md)；修补依据见 [补丁留痕](docs/fork-patches-20261206.md)。

## 功能说明

- [文件清理](docs/garbage-cleanup.md)
- [云端翻译与本机备用](docs/llm-refusal.md)
- [本机模型管理](docs/local-models.md)

主要能力：

- **翻译**：兼容云端大模型接口与本机备用模型，主备接口独立配置温度；旧版翻译引擎已移除（旧配置自动迁移）。
- **刮削**：多站点聚合择优、字段优先模式、断路器与站点限流保护；本分支新增 libredmm、javrate、avfan、javarchive、heyzo、caribbeancom 六个来源。
- **资源**：演员头像、字幕、水印等第三方资源按各自来源自备；本分支不再内置下载入口。
- **本机模型**：可配置监听端口，配合 llama.cpp 等本地服务使用（详见上方文档）。
- **图片与元数据**：低分辨率封面可选 AI 超分（SRMD 引擎，默认关闭）；LTX 破解专属水印；TMDb 演员信息补全；日志页分页回看。

### 评价后缀保留

入口在「设置」→「命名」→「马赛克命名规则」→「评价后缀词表」。词表内的词以空格分隔、大小写敏感、按完整词匹配；留空即关闭。
开启后，原文件名末尾「-」后全是词表词时，该后缀保留到整理后文件名末尾（分段号之前），随行文件与同名字幕沿用；已带后缀的成品不会重复追加，NFO 标题与标签不含该后缀。
只有最后一级文件夹模板含标题/原标题字段时，文件夹名才在末尾接后缀。
末段混有词表外的词时，该片不清理、不发请求、留原地，日志单列「留原地（评价后缀待检查）N」。

### 演员署名确认

来源给出「名A（名B）」组合演员名时，程序按本作翻译前的标题与简介确认署名：只有其中一个名字唯一出现时才采用，并同步两个演员字段；对不上则保留原样。素人片与 FC2 不走这一步。

## 安装与运行

- **安装包**：见本仓库 [Releases](https://github.com/Alan1007875994/mdcx-K4nM1n9/releases)，仅提供 Windows（`x86_64`）构建。
- **本地源码运行**（验收方式）：
  - 要求 Python 3.13.4 或更新版本、[uv](https://docs.astral.sh/uv/getting-started/installation/)；
  - `uv sync --locked --dev`；
  - `uv run main.py`。
- 配置、运行数据放在 `userdata/`；水印图放 `userdata/watermark/`；演员库选中自备的 `Actress-*.db`。

## 开发与构建

开发环境、测试、版本递增与 `.ui` 修改流程见 [开发说明](CONTRIBUTING.md)。
本分支提供仅构建 Windows 安装包的手动工作流，产物与校验和随 Release 发布；macOS 构建脚本保留，但未随本分支发布。

## v1.1.1 变更摘要

- **演员头像补全日志精简**：只逐条记录真正发生写操作的演员（更新成功 / 上传失败）；未找到头像、下载失败与跳过只在结尾汇总报数，成功记录不再被海量日志淹没。
- **版本行标识修正**：主窗口两处残留的旧标识改为 `mdcx-K4nM1n9 · 独立分支`。
- 详细条目见 [发布说明](changelog.md) 的 v1.1.1 段。

## v1.1.0 变更摘要

- **仓库内容独立化**：移除上游双平台发布流程与上游指挥流程文件；运行时代码不再访问上游私有资源仓库；四个资源下载入口从界面撤除，资源改为自备。
- **说明重构**：README、软件内说明页、CONTRIBUTING 与 AGENTS 按本分支事实重写；上游致谢与版本历史保留。
- **构建属性**：Windows 文件属性 `CompanyName` 改为 `mdcx-K4nM1n9`；版本行标识为 `mdcx-K4nM1n9 · 独立分支`。
- 详细条目见 [发布说明](changelog.md) 的 v1.1.0 段。

## 授权许可

本项目在 GPLv3 许可下发行，并保留原项目的附加条款：仅供学习与技术交流；请勿在公共平台宣传；遵守当地法律法规；使用后果自负；禁止商业用途。