# ThePornDB 刮削失败：上游已修，本 fork 待同步

> 状态：待 maintainer 决定。本文件只记录问题、上游修复位置与建议同步顺序，不代表已修。

## 现象

用户长期用本 fork 的 v1.3.12 Windows exe 做日常刮削，近期刮 ThePornDB 元数据整批失败。
日志原文（关键词已脱敏）：

```
00:13:16  WARN  检测到异常 URL，已清理: .../scenes?parse=<系列名 日期>&per_page=100 -> ...%20...
00:13:33  WARN  [断路器] theporndb 本次运行停用：允许的请求尝试已耗尽，未取得页面
00:14:40  INFO  翻译失败、保留原文清单：...（本轮 ThePornDB 元数据未取到）
```

配置里 ThePornDB token 已填好，不是配置缺失。用户希望继续用本 fork 的 exe，所以在这里记录，而不是让他改用上游版本。

## 上游修复（Hazard804/mdcx，已随 220261205 于 2026-12-05 发布）

| 提交 | 修复内容 | 主要文件 |
|---|---|---|
| `ef2c27e5` | ThePornDB 命中 Cloudflare 429：站点单独限速 1.5 req/s、并发闸门、主机级共享冷却；搜索关键词 `urlencode` 编码（消除上面的「检测到异常 URL」） | `mdcx/crawlers/theporndb.py`、`mdcx/web_async.py`、测试 |
| `da3573ec` | `per_page` 从 100 改为接口上限 25（100 会返回 422，文件名搜索整条链路失效） | `mdcx/crawlers/theporndb.py`、测试 |
| `2676dd39` | 搜索命中复用条目省一次详情请求；导演 `directors` 数组；演员逐条容错；日期 ±1 天；关键词去重 | `mdcx/crawlers/theporndb.py`、测试 |

发行说明：https://github.com/Hazard804/mdcx/releases/tag/220261205

## 同步难点

三个 patch 直接 `git apply` 全部失败：两边 `theporndb.py` 差约 5.5 KB、`web_async.py` 差约 23 KB，
12-04 之后各走各的，结构已不同；本 fork 还有独有的本机模型功能，不能整体替换文件。需要逐处手工对齐。

## 建议顺序

1. 先 `da3573ec`（一行 `per_page=100` → `25`，正对日志里的 422 / 文件名链路失效）。
2. 再 `ef2c27e5` 的限速与 `urlencode`（正对日志里的 429 与异常 URL）。
3. 最后 `2676dd39`（字段准确性，用户当前主要堵在第 1、2 步）。

同步后需在本 fork 的 Windows exe 上实测一次 ThePornDB 刮削；这里只做了日志与 patch 对照，没有跑源码测试。
