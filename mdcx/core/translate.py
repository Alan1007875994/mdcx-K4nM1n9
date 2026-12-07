import re
import time
from dataclasses import dataclass

import zhconv

from ..base.translate import (
    TranslationBatchTracker,
    format_translator_label,
    get_translator_skip_reason,
    translate_with_engine,
)
from ..base.web import get_actorname
from ..config.enums import FieldRule, FixedScrapingType, Language, TagInclude, Translator
from ..config.manager import manager
from ..config.resources import resources
from ..gen.field_enums import CrawlerResultFields
from ..llm import is_loopback_url
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult
from ..number import get_number_letters
from ..signals import signal
from ..utils import clean_list, get_used_time
from ..utils.language import is_japanese, is_probably_english_for_translation
from .actor_quality import is_pure_suren_actor, valid_suren_actor_names
from .mosaic import UMR_STAGE_TAGS, get_umr_stage_tag, has_umr_mark, normalize_mosaic

AVWIKI_SCRAPING_TYPES = {
    FixedScrapingType.YOUMA,
    FixedScrapingType.SUREN,
    FixedScrapingType.FC2,
}


def _has_unknown_or_empty_actor(res: CrawlersResult) -> bool:
    unknown_actor = manager.config.actor_no_name.strip()
    actors = [actor.strip() for actor in res.actors if actor.strip()]
    if not actors:
        return True
    return len(actors) == 1 and actors[0] == unknown_actor


def _should_query_avwiki_actor(res: CrawlersResult) -> bool:
    if res.scraping_type == FixedScrapingType.YOUMA:
        return _has_unknown_or_empty_actor(res)
    return res.scraping_type in AVWIKI_SCRAPING_TYPES


def translate_info(json_data: CrawlersResult, has_sub: bool, umr_stage: str = ""):
    xml_info = resources.info_mapping_data
    if xml_info is not None and len(xml_info) == 0:
        return json_data
    tag_translate = manager.config.get_field_config(CrawlerResultFields.TAGS).translate
    series_translate = manager.config.get_field_config(CrawlerResultFields.SERIES).translate
    studio_translate = manager.config.get_field_config(CrawlerResultFields.STUDIO).translate
    publisher_translate = manager.config.get_field_config(CrawlerResultFields.PUBLISHER).translate
    director_translate = manager.config.get_field_config(CrawlerResultFields.DIRECTORS).translate
    tag_language = manager.config.get_field_config(CrawlerResultFields.TAGS).language
    series_language = manager.config.get_field_config(CrawlerResultFields.SERIES).language
    studio_language = manager.config.get_field_config(CrawlerResultFields.STUDIO).language
    publisher_language = manager.config.get_field_config(CrawlerResultFields.PUBLISHER).language
    director_language = manager.config.get_field_config(CrawlerResultFields.DIRECTORS).language
    fields_rule = manager.config.fields_rule

    tag_include = manager.config.nfo_tag_include
    tag = json_data.tag
    remove_key = [
        "HD高画质",
        "HD高畫質",
        "高画质",
        "高畫質",
        "無碼流出",
        "无码流出",
        "無碼破解",
        "无码破解",
        *UMR_STAGE_TAGS.values(),
        "無碼片",
        "无码片",
        "有碼片",
        "有码片",
        "無碼",
        "无码",
        "有碼",
        "有码",
        "流出",
        "国产",
        "國產",
    ]
    for each_key in remove_key:
        tag = tag.replace(each_key, "")

    # 映射tag并且存在xml_info时，处理tag映射
    if tag_translate:
        tag_list = re.split(r"[,，]", tag)
        tag_new = []
        for each_info in tag_list:
            if each_info:  # 为空时会多出来一个
                info_data = resources.get_info_data(each_info)
                each_info = info_data.get(tag_language)
                if each_info and each_info not in tag_new:
                    tag_new.append(each_info)
        tag = ",".join(tag_new)

    # tag去重/去空/排序
    tag = clean_list(tag)

    # 添加演员
    if TagInclude.ACTOR in tag_include:
        whitelist = manager.config.nfo_tag_actor_contains
        for actor in json_data.actors:
            if not whitelist or actor in whitelist:
                nfo_tag_actor = manager.config.nfo_tag_actor.replace("actor", actor)
                tag = nfo_tag_actor + "," + tag

    # 添加番号前缀
    letters = json_data.letters
    if TagInclude.LETTERS in tag_include and letters and letters != "未知车牌":
        # 去除素人番号前缀数字
        if FieldRule.DEL_NUM in fields_rule:
            temp_n = re.findall(r"\d{3,}([a-zA-Z]+-\d+)", json_data.number)
            if temp_n:
                letters = get_number_letters(temp_n[0])
                json_data.letters = letters
                json_data.number = temp_n[0]
        tag = letters + "," + tag
        tag = tag.strip(",")

    # 添加字幕、马赛克信息到tag中
    mosaic = normalize_mosaic(json_data.mosaic)
    json_data.mosaic = mosaic
    if has_sub and TagInclude.CNWORD in tag_include:
        tag += ",中文字幕"
    if mosaic and TagInclude.MOSAIC in tag_include:
        tag += "," + mosaic
        if has_umr_mark(mosaic) and (stage_tag := get_umr_stage_tag(umr_stage)):
            tag += "," + stage_tag

    # 添加系列、制作、发行信息到tag中
    series = json_data.series
    studio = json_data.studio
    publisher = json_data.publisher
    director = json_data.director
    if not studio and publisher:
        studio = publisher
    if not publisher and studio:
        publisher = studio

    # 系列
    if series:  # 为空时会匹配所有
        if series_translate:  # 映射
            info_data = resources.get_info_data(series)
            series = info_data.get(series_language, "")
        if series and TagInclude.SERIES in tag_include:  # 写nfo
            nfo_tag_series = manager.config.nfo_tag_series.replace("series", series)
            if nfo_tag_series:
                tag += f",{nfo_tag_series}"

    # 片商
    if studio:
        if studio_translate:
            info_data = resources.get_info_data(studio)
            studio = info_data.get(studio_language, "")
        if studio and TagInclude.STUDIO in tag_include:
            nfo_tag_studio = manager.config.nfo_tag_studio.replace("studio", studio)
            if nfo_tag_studio:
                tag += f",{nfo_tag_studio}"

    # 发行
    if publisher:
        if publisher_translate:
            info_data = resources.get_info_data(publisher)
            publisher = info_data.get(publisher_language, "")
        if publisher and TagInclude.PUBLISHER in tag_include:
            nfo_tag_publisher = manager.config.nfo_tag_publisher.replace("publisher", publisher)
            if nfo_tag_publisher:
                tag += f",{nfo_tag_publisher}"

    # 导演
    if director and director_translate:
        info_data = resources.get_info_data(director)
        director = info_data.get(director_language, "")

    if tag_language == Language.ZH_CN:
        tag = zhconv.convert(tag, "zh-cn")
    elif tag_language == Language.ZH_TW:
        tag = zhconv.convert(tag, "zh-hant")

    # tag去重/去空/排序
    tag = clean_list(tag)

    json_data.tag = tag.strip(",")
    json_data.series = series
    json_data.studio = studio
    json_data.publisher = publisher
    json_data.director = director
    return json_data


@dataclass(frozen=True)
class AvwikiActorQueryResult:
    ok: bool
    value: str
    elapsed: float
    pure_actors: list[str]
    rejected_impure: bool = False


def _avwiki_query_number(res: CrawlersResult) -> str:
    number = res.number
    if FieldRule.DEL_NUM in manager.config.fields_rule:
        if temp_n := re.findall(r"\d{3,}([a-zA-Z]+-\d+)", number):
            return temp_n[0]
    return number


def _apply_suren_avwiki_actor_result(res: CrawlersResult, pure_actors: list[str]) -> None:
    """Apply validated Av-wiki actors onto a suren result while keeping actors/all_actors sources consistent."""
    prev_actor = res.actor
    if not prev_actor or res.field_sources.get(CrawlerResultFields.ACTORS) == "av-wiki":
        res.actors = list(pure_actors)
        res.all_actors = list(pure_actors)
        res.field_sources[CrawlerResultFields.ACTORS] = "av-wiki"
        res.field_sources[CrawlerResultFields.ALL_ACTORS] = "av-wiki"
        return

    actor_list = list(res.all_actors)
    res.actors = list(pure_actors)
    res.field_sources[CrawlerResultFields.ACTORS] = "av-wiki"
    if actor_list:
        replaced = False
        updated_list: list[str] = []
        for item in actor_list:
            if prev_actor in item:
                for actor in pure_actors:
                    if actor not in updated_list:
                        updated_list.append(actor)
                replaced = True
            elif item not in updated_list:
                updated_list.append(item)
        res.all_actors = updated_list
        if replaced and updated_list == pure_actors:
            res.field_sources[CrawlerResultFields.ALL_ACTORS] = "av-wiki"
    else:
        res.all_actors = list(pure_actors)
        res.field_sources[CrawlerResultFields.ALL_ACTORS] = "av-wiki"


async def query_avwiki_actor(res: CrawlersResult) -> AvwikiActorQueryResult:
    """Query Av-wiki for a suren movie and validate the returned actors as pure stage names."""
    start_time = time.time()
    result, temp_actor = await get_actorname(_avwiki_query_number(res))
    elapsed = round(time.time() - start_time, 2)
    if not result:
        return AvwikiActorQueryResult(ok=False, value=temp_actor, elapsed=elapsed, pure_actors=[])
    parsed = [a.strip() for a in temp_actor.split(",") if a.strip()]
    pure = valid_suren_actor_names(parsed)
    if not pure:
        return AvwikiActorQueryResult(
            ok=False,
            value=temp_actor,
            elapsed=elapsed,
            pure_actors=[],
            rejected_impure=True,
        )
    return AvwikiActorQueryResult(ok=True, value=",".join(pure), elapsed=elapsed, pure_actors=pure)


def _translate_suren_avwiki_actor(res: CrawlersResult, query: AvwikiActorQueryResult) -> None:
    if query.ok:
        _apply_suren_avwiki_actor_result(res, query.pure_actors)
        LogBuffer.log().write(f"\n 👩🏻 Av-wiki done! Actor's real Japanese name is '{query.value}' ({query.elapsed}s)")
    elif query.rejected_impure:
        LogBuffer.log().write(f"\n ⚪ Av-wiki: 没有合格的纯演员名 ({query.elapsed}s)")
    else:
        marker = "⚪" if query.value == "No Result!" else "🔴"
        LogBuffer.log().write(f"\n {marker} Av-wiki failed! {query.value} ({query.elapsed}s)")


async def translate_actor(res: CrawlersResult, *, avwiki_result: AvwikiActorQueryResult | None = None):
    # 网络请求真实的演员名字
    actor_realname = manager.config.actor_realname

    # 非读取模式，勾选了使用真实名字时; 读取模式，勾选了允许更新真实名字时
    if actor_realname:
        if res.scraping_type == FixedScrapingType.SUREN:
            if _should_query_avwiki_actor(res):
                query = avwiki_result if avwiki_result is not None else await query_avwiki_actor(res)
                _translate_suren_avwiki_actor(res, query)
        elif _should_query_avwiki_actor(res):
            start_time = time.time()
            result, temp_actor = await get_actorname(res.number)
            if result:
                actor: str = res.actor
                actor_list = res.all_actors
                res.actor = temp_actor
                # 从actor_list中循环查找元素是否包含字符串temp_actor，有则替换
                for item in actor_list:
                    if item.find(actor) != -1:
                        actor_list[actor_list.index(item)] = temp_actor
                res.all_actors = actor_list

                LogBuffer.log().write(
                    f"\n 👩🏻 Av-wiki done! Actor's real Japanese name is '{temp_actor}' ({get_used_time(start_time)}s)"
                )
            else:
                marker = "⚪" if temp_actor == "No Result!" else "🔴"
                LogBuffer.log().write(f"\n {marker} Av-wiki failed! {temp_actor} ({get_used_time(start_time)}s)")

    # 如果不映射，返回
    if not manager.config.get_field_config(CrawlerResultFields.ACTORS).translate:
        return res

    # 映射表数据加载失败，返回
    xml_actor = resources.actor_mapping_data
    if xml_actor is not None and len(xml_actor) == 0:
        return res

    map_actor_names(res)
    map_actor_names(res, True)

    return res


def map_actor_names(res: CrawlersResult, all_actors=False):
    actors = res.all_actors if all_actors else res.actors
    field_name = CrawlerResultFields.ALL_ACTORS if all_actors else CrawlerResultFields.ACTORS
    lang = manager.config.get_field_config(field_name).language
    is_suren = res.scraping_type == FixedScrapingType.SUREN
    confirmed, _ = getattr(res, "_work_actor_credits", (set(), set()))
    # 查询映射表
    mapped = []
    for name in actors:
        if not name:
            continue
        actor_data = resources.get_actor_data(name)
        mapped_name = actor_data.get(lang)
        if name in confirmed:
            # An exact jp main name still takes precedence over another entry's alias.
            xml_actor = resources.actor_mapping_data
            main_entries = xml_actor.xpath("//a[@jp=$name]", name=name) if xml_actor is not None else []
            if main_entries:
                mapped_name = main_entries[0].get(lang)
            mapped_name = mapped_name or name
        if is_suren and not is_pure_suren_actor(mapped_name):
            if is_pure_suren_actor(name):
                LogBuffer.log().write(
                    f"\n ⚪ {field_name.value}: 演员映射结果非纯演员名（{name} -> {mapped_name}），保留映射前名字"
                )
                final_name = name
            else:
                LogBuffer.log().write(
                    f"\n ⚪ {field_name.value}: 演员映射结果非纯演员名（{name} -> {mapped_name}），已跳过"
                )
                continue
        else:
            final_name = mapped_name
        if final_name not in mapped:
            mapped.append(final_name)

    if all_actors:
        res.all_actors = mapped
    else:
        res.actors = mapped


async def build_actor_constraints(json_data: CrawlersResult, movie_number: str = "") -> dict[str, str]:
    constraints: dict[str, str] = {}
    cfg = getattr(manager, "config", None)
    unknown_actor = getattr(cfg, "actor_no_name", "未知演员").strip() if cfg else "未知演员"
    all_names = list(dict.fromkeys([a.strip() for a in (json_data.actors + json_data.all_actors) if a and a.strip()]))

    pending_actors: list[str] = []
    for name in all_names:
        if name == unknown_actor:
            continue
        # 带拉丁字母的网名、称呼（如 FC2-1013835 的「Q太郎」）照原样保留
        if re.search(r"[a-zA-Z]", name):
            constraints[name] = name
            continue

        actor_data = resources.get_actor_data(name)
        zh_cn = actor_data.get("zh_cn", "").strip() if actor_data else ""
        if actor_data.get("has_name") and zh_cn and not is_japanese(zh_cn):
            constraints[name] = zh_cn
        else:
            pending_actors.append(name)

    if pending_actors:
        num_tag = f"[{movie_number}] " if movie_number else ""
        tc = getattr(cfg, "translate_config", None)
        if tc and Translator.LLM in getattr(tc, "translate_by", []) and not get_translator_skip_reason(Translator.LLM):
            primary_is_local = is_loopback_url(str(tc.llm_url))
            primary_extra_body = None
            user_prompt = (
                "请将以下日本演员/人名翻译为简体中文译名。每一行一个，格式必须为：日文原名 -> 中文译名。不得添加任何解释或其他内容。\n"
                "日文原名列表：\n" + "\n".join(pending_actors)
            )
            if tc.llm_thinking == "enabled":
                primary_extra_body = {"thinking": {"type": "enabled"}}
            elif tc.llm_thinking == "disabled":
                primary_extra_body = {"thinking": {"type": "disabled"}}
                if primary_is_local:
                    # llama.cpp 不认 thinking.type，用 chat_template_kwargs 才能真正关思考。
                    primary_extra_body["chat_template_kwargs"] = {"enable_thinking": False}
                    # /no_think 必须放在 user 消息末尾才生效。
                    user_prompt = user_prompt.rstrip() + "\n/no_think"
            actor_system_prompt = (
                "You are a professional Japanese to Chinese translator specializing in Japanese names."
            )
            request = {
                "system_prompt": actor_system_prompt,
                "user_prompt": user_prompt,
                "temperature": tc.llm_temperature,
                "max_try": 1 if primary_is_local else tc.llm_max_try,
                "log_fn": signal.add_log,
                "extra_body": primary_extra_body,
                # 本机模型给 180s，云端沿用配置超时。
                "request_timeout": 180.0 if primary_is_local else None,
            }
            try:
                async with manager.acquire_computed() as computed:
                    primary_client = computed.llm_client
                    translated = await primary_client.ask(model=tc.llm_model, **request)

                if translated and translated.strip():
                    parsed_any = False
                    for raw_line in translated.splitlines():
                        line = raw_line.strip().lstrip("-*• 	")
                        delimiter = "->" if "->" in line else ("→" if "→" in line else None)
                        if delimiter:
                            orig, trans = line.split(delimiter, 1)
                            orig = orig.strip().lstrip("-*• 1234567890.、	")
                            trans = trans.strip()
                            if orig and trans and orig in pending_actors:
                                constraints[orig] = trans
                                parsed_any = True
                    if not parsed_any:
                        signal.add_log(f"⚠️ {num_tag}人名对照获取失败")
                else:
                    signal.add_log(f"⚠️ {num_tag}人名对照获取失败")
            except Exception:
                signal.add_log(f"⚠️ {num_tag}人名对照获取失败")
        else:
            signal.add_log(f"⚠️ {num_tag}人名对照获取失败")

    return constraints


async def translate_title_outline(json_data: CrawlersResult, cd_part: str, movie_number: str):
    title_language = manager.config.get_field_config(CrawlerResultFields.TITLE).language
    title_translate = manager.config.get_field_config(CrawlerResultFields.TITLE).translate
    outline_language = manager.config.get_field_config(CrawlerResultFields.OUTLINE).language
    outline_translate = manager.config.get_field_config(CrawlerResultFields.OUTLINE).translate
    translate_by = manager.config.translate_config.translate_by
    if title_language == Language.JP and outline_language == Language.JP:
        return
    trans_title = ""
    trans_outline = ""
    title_is_jp = is_japanese(json_data.title)
    title_is_en = is_probably_english_for_translation(json_data.title)
    title_translation_applied = False
    outline_translation_applied = False

    # 处理title：中文标题也交给同一套大模型调用做精简
    if title_language != Language.JP:
        if title_translate and json_data.title.strip():
            trans_title = json_data.title

    # 处理outline
    if (
        json_data.outline
        and outline_language != Language.JP
        and outline_translate
        and (is_japanese(json_data.outline) or is_probably_english_for_translation(json_data.outline))
    ):
        trans_outline = json_data.outline

    actor_constraints = await build_actor_constraints(json_data, movie_number=movie_number)

    # 翻译
    if manager.config.translate_config.translate_by and (
        (trans_title and title_translate) or (trans_outline and outline_translate)
    ):
        start_time = time.time()
        translate_by_list = manager.config.translate_config.translate_by.copy()
        for each in translate_by_list:
            if skip_reason := get_translator_skip_reason(each):
                skip_label = format_translator_label(each)
                LogBuffer.log().write(f"\n 🟡 Translation skipped!({skip_label}) {skip_reason}")
                continue
            result = await translate_with_engine(
                each,
                trans_title,
                trans_outline,
                title_language=title_language,
                outline_language=outline_language,
                movie_number=movie_number,
                actor_constraints=actor_constraints,
            )
            if result.title_fallback:
                title_dest = "转本机备用" if result.title_interface == "本机备用" else "转备用接口"
                LogBuffer.log().write(f"\n 标题：主模型失败，{title_dest}")
            if result.outline_fallback:
                outline_dest = "转本机备用" if result.outline_interface == "本机备用" else "转备用接口"
                LogBuffer.log().write(f"\n 简介：主模型失败，{outline_dest}")
            if result.error:
                LogBuffer.log().write(
                    f"\n 🔴 Translation failed!({result.label})({get_used_time(start_time)}s) Error: {result.error}"
                )
                continue
            if result.translated_title:
                json_data.title = result.title
                title_translation_applied = True
            if result.translated_outline:
                json_data.outline = result.outline
                outline_translation_applied = True
                json_data.outline_from = each
            translated_fields = [
                name
                for name, applied in (("标题", result.translated_title), ("简介", result.translated_outline))
                if applied
            ]
            preserved_fields = [
                name
                for name, source, applied in (
                    ("标题", trans_title, result.translated_title),
                    ("简介", trans_outline, result.translated_outline),
                )
                if source and not applied
            ]
            if translated_fields:
                status = "部分翻译完成" if preserved_fields else "翻译成功"
                details = "已翻译：" + "、".join(translated_fields)
            else:
                status, details = "未获得译文", ""
            if preserved_fields:
                details += ("；" if details else "") + "保留原文：" + "、".join(preserved_fields)
            LogBuffer.log().write(f"\n 📝 {status}({result.label})({get_used_time(start_time)}s) | {details}")
            break
        else:
            LogBuffer.log().write(
                f"\n 🔴 Translation failed! {translate_by} 均失败或不可用！({get_used_time(start_time)}s)"
            )

        # 按最终应用结果补记兜底；底层已记录的失败由 tracker 去重并保留原因。
        for field_name, source, applied in (
            ("标题", trans_title, title_translation_applied),
            ("简介", trans_outline, outline_translation_applied),
        ):
            if source and not applied:
                TranslationBatchTracker.record_failure(movie_number, field_name, "未获得译文或接口不可用")

    # 简繁转换
    if title_language == "zh_cn" and (not trans_title or title_translation_applied or not (title_is_jp or title_is_en)):
        json_data.title = zhconv.convert(json_data.title, "zh-cn")
    elif title_language == "zh_tw" and (
        not trans_title or title_translation_applied or not (title_is_jp or title_is_en)
    ):
        json_data.title = zhconv.convert(json_data.title, "zh-hant")
        json_data.mosaic = zhconv.convert(json_data.mosaic, "zh-hant")

    if outline_language == "zh_cn" and (
        not trans_outline
        or outline_translation_applied
        or not (is_japanese(json_data.outline) or is_probably_english_for_translation(json_data.outline))
    ):
        json_data.outline = zhconv.convert(json_data.outline, "zh-cn")
    elif outline_language == "zh_tw" and (
        not trans_outline
        or outline_translation_applied
        or not (is_japanese(json_data.outline) or is_probably_english_for_translation(json_data.outline))
    ):
        json_data.outline = zhconv.convert(json_data.outline, "zh-hant")

    return json_data
