# Fork 定制补丁留痕（2026-12-06）

本文件记录 `Alan1007875994/mdcx-K4nM1n9` 相对 `Marcus515J/mdcx` v1.3.13 的两处修补，
包含问题证据、上游依据、改动范围与验证边界，供复核与回滚。

## 1. 本机模型端口可配置

### 问题证据

- llama-server 自身日志（用户本机，2026-12-05）：

```
warn: LLAMA_ARG_PORT environment variable is set, but will be overwritten by command line argument --port
0.09.500.944 I srv  server_on_li: listening on http://127.0.0.1:8080
```

- 用户设置了用户级环境变量 `LLAMA_ARG_PORT=8081`，但 MDCx 原生启动仍监听 8080。
- 源码核对：`mdcx/local_model.py` 第 24 行 `LOCAL_URL = "http://127.0.0.1:8080/v1"`、
  第 179 行健康探测、第 236 行占用检查、第 260–261 行 `--port 8080` 四处写死；
  `TranslateConfig` 只有 `local_model_search_root/server_path/path` 三个本机模型字段，没有 port。
- 界面「将所选本机模型设为备用」按钮（`apply_fallback`）把备用地址强制写回 `LOCAL_URL`，
  所以在界面改 8081 保存后会被覆盖。

### 改动

| 文件 | 改动 |
|---|---|
| `mdcx/local_model.py` | 新增 `DEFAULT_PORT=8080`、`local_base_url()`/`local_api_url()`；`LocalModelService.__init__(port)`，健康探测、占用检查、`--port` 与两条提示文案跟随端口 |
| `mdcx/config/models.py` | `TranslateConfig` 新增 `local_model_port: int = 8080`（1–65535） |
| `mdcx/controllers/main_window/local_model_settings.py` | 「本机模型管理」新增「服务端口」QSpinBox；`apply_fallback()` 按当前端口生成备用地址；新增 `sync_port()` |
| `mdcx/controllers/main_window/llm_settings.py` | 读写配置时同步端口 |
| `docs/local-models.md` | 补端口说明 |

### 兼容性

默认值 8080 与现状一致，旧配置缺字段按 8080 处理，无需迁移。运行中的服务不热切端口，需停止后重启生效。

## 2. ThePornDB 刮削整批失败

### 问题证据（用户本机日志原文，关键词已脱敏）

```
00:13:16  WARN  检测到异常 URL，已清理: .../scenes?parse=<系列名 日期>&per_page=100 -> ...%20...
00:13:33  WARN  [断路器] theporndb 本次运行停用：允许的请求尝试已耗尽，未取得页面
00:14:40  INFO  翻译失败、保留原文清单：...（本轮 ThePornDB 元数据未取到）
```

配置里 ThePornDB token 已填好，不是配置缺失。

### 上游依据

`Hazard804/mdcx` 于 2026-12-04 的三个提交，随发行 `220261205`（2026-12-05）发布：

| 提交 | 修复 |
|---|---|
| `ef2c27e5` | ThePornDB 429 限流：站点单独限速 1.5 req/s、并发闸门、主机级冷却、`urlencode` 关键词 |
| `da3573ec` | `per_page` 100 → 25（超过接口上限返回 422） |
| `2676dd39` | 搜索命中复用、`directors` 数组、演员逐条容错、日期 ±1 天、关键词去重 |

### 改动（手工等价移植，非原样 cherry-pick）

三个 patch 直接 `git apply` 全部失败：两边 `theporndb.py` 差约 5.5 KB、`web_async.py` 差约 23 KB，
12-04 后结构不同；本 fork 还有独有的本机模型功能，不能整体替换文件。因此按效果手工移植：

| 文件 | 改动 |
|---|---|
| `mdcx/crawlers/theporndb.py` | `is_rate_limited()` 限流判定并在换类型/hash 失败时早停；关键词 `urlencode` + `per_page=25`；首个关键词有结果但无匹配时不再搜更宽泛关键词；`iter_names()`/`day_diff()`；导演读 `directors` 数组；演员逐条容错；日期 ±1 天；关键词去重 |
| `mdcx/web_async.py` | `AsyncWebLimiters.HOST_RATE_OVERRIDES` 增加 `api.theporndb.net: 1.5`，`get()` 按覆盖表取速率 |
| `tests/crawlers/test_theporndb.py` | 搜索 URL 断言改为编码后的 `per_page=25` |
| `tests/crawlers/test_theporndb_rate_limit.py` | 新增：限流判定、站点限速、容错解析、日期 ±1 天的单元测试 |

### 有意的取舍

上游 `2676dd39` 的「搜索命中后复用搜索条目、省掉一次详情请求」重构了 `get_real_url` 的返回结构
（`str` → `tuple`）及 `_scrape_kind` 消费方式，收益是少一次请求而非修复失败，风险相对高，**本次未移植**。
如需后续跟进，单独评估。

## 3. 发行与留痕

- 版本标签 `v1.0.0`，四版本源（`consts.py` / `pyproject.toml` / `uv.lock` / `changelog.md` 首行）已同步。
- **应用名 `mdcx-K4nM1n9`，版本从 v1.0.0 起算**：与上游 Marcus 的 `MDCx v1.3.x` 双重区分。
  应用名通过构建参数 `--app-name mdcx-K4nM1n9` 设置，Python 包名 `mdcx` 不变（导入路径不受影响）。
- 构建走本 fork 新增的 `.github/workflows/build-windows.yml`（workflow_dispatch，仅 Windows）。
  原 `release.yml` 仅去掉了 push tag 自动触发（避免同标签重复建 Release），其余不动。
- 产物 SHA256 随 Release 发布；下载地址见对应 Release 页。
- **测试范围的取舍**：出包 workflow 的针对性测试沿用上游 `release.yml` 原有的 3 个文件
  （`test_version` / `test_release_version` / `test_config_conversion`），加上本补丁相关的
  `test_theporndb` / `test_theporndb_rate_limit` / `test_local_model`。
  未纳入 `test_llm_settings_ui.py`：该文件在 offscreen 环境下有既有的
  `RuntimeError: wrapped C/C++ object of type Signals has been deleted`（PyQt 全局信号对象在测试间被销毁），
  与本次补丁无关；上游原版出包流程本来也不跑它。首次构建曾把它纳入，结果 96 passed / 18 error，
  剔除后重新构建。证据见 Actions run 47552533976 日志。
- 回滚：本 fork 的 `master` 分支保持 Marcus v1.3.13 原样；定制内容全部在补丁分支与 `v1.0.0` 标签，
  删除标签即可回到干净 fork 状态。
- 旧版 `v1.3.14`（曾短暂发布，版号与 Marcus 规则撞车）已删除 Release 与 tag，作废。
