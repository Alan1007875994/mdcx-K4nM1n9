import re
from typing import Any

from .enums import CleanAction, DownloadableFile, HDPicSource, Translator, UpscaleTarget, Website

CURRENT_CONFIG_VERSION = 3


def _str_to_list(v: str | list[Any] | None, sep: str = ",", unique: bool = True) -> list[str]:
    if v is None:
        return []
    if isinstance(v, list):
        items = [str(item).strip() for item in v]
    else:
        items = [item.strip() for item in v.replace("，", sep).split(sep)]
    items = [item for item in items if item]
    if unique:
        return list(dict.fromkeys(items))
    return items


def _enum_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _migrate_download_file_option(value: Any) -> Any:
    value = _enum_value(value)
    if value == "youma_use_poster":
        return None
    if value == DownloadableFile.POSTER_AUTO_BEST.value:
        return DownloadableFile.POSTER_AUTO_BEST.value
    return value


def _is_removed_airav_site(site: object) -> bool:
    return site == Website.AIRAV or site == Website.AIRAV.value


def _migrate_site_list(value: Any) -> Any:
    if isinstance(value, str):
        return [site for site in _str_to_list(value, ",") if not _is_removed_airav_site(site)]
    if isinstance(value, list | set):
        return [site for site in value if not _is_removed_airav_site(site)]
    return value


def _migrate_field_config_sites(value: Any) -> None:
    if not isinstance(value, dict):
        return
    sites = value.get("site_prority")
    if isinstance(sites, list):
        value["site_prority"] = [site for site in sites if not _is_removed_airav_site(site)]


def _migrate_removed_hd_pic_sources(data: dict[str, Any]) -> None:
    valid_values = {HDPicSource.AMAZON.value}
    hd_pics = data.get("download_hd_pics")
    if isinstance(hd_pics, str):
        items: list[Any] = _str_to_list(hd_pics, ",")
    elif isinstance(hd_pics, list | set):
        items = list(hd_pics)
    else:
        return
    data["download_hd_pics"] = [item for item in items if str(_enum_value(item)) in valid_values]


def _migrate_upscale_options(data: dict[str, Any]) -> None:
    """超分改为内部固定策略，只保留开关与作用范围。

    旧版本暴露过倍数、触发条件、大小/高度阈值，普通用户无法判断该怎么填，
    改成内部按画质最优固定后这些字段全部失效，统一在这里删除，避免保存时又写回配置。
    同时过滤掉已废弃的 fanart 目标。
    """
    for key in ("upscale_scale", "upscale_trigger", "upscale_max_kb", "upscale_max_height"):
        data.pop(key, None)

    targets = data.get("upscale_targets")
    if isinstance(targets, str):
        items: list[Any] = _str_to_list(targets, ",")
    elif isinstance(targets, list | set):
        items = list(targets)
    else:
        return
    valid = {UpscaleTarget.POSTER.value, UpscaleTarget.THUMB.value}
    kept = [str(_enum_value(item)) for item in items if str(_enum_value(item)) in valid]
    data["upscale_targets"] = list(dict.fromkeys(kept)) or [UpscaleTarget.POSTER.value]


def _migrate_tmdb_actor_info(data: dict[str, Any]) -> None:
    """v3: 增加可选的 TMDb 演员信息补充 API 密钥。"""
    api_key = data.get("tmdb_api_key", "")
    data["tmdb_api_key"] = api_key.strip() if isinstance(api_key, str) else ""


def _migrate_builtin_naming_templates(data: dict[str, Any]) -> None:
    """将旧版内置命名模板迁移为 Jinja2 写法。"""

    mapping = {
        "actor": "{{ actor }}",
        "number actor": "{{ number }} {{ actor }}",
        "number": "{{ number }}",
        "number title": "{{ number }} {{ title }}",
        "[number]title": "[{{ number }}]{% if title and title != number %}{{ title }}{% endif %}",
        "letters/number": "{{ letters }}/{{ number }}",
        "actor/number actor": "{{ actor }}/{{ number }} {{ actor }}",
        "{actor}": "{{ actor }}",
        "{number} {actor}": "{{ number }} {{ actor }}",
        "{number}": "{{ number }}",
        "{number} {title}": "{{ number }} {{ title }}",
        "[{number}]{title}": "[{{ number }}]{% if title and title != number %}{{ title }}{% endif %}",
        "{letters}/{number}": "{{ letters }}/{{ number }}",
        "{actor}/{number} {actor}": "{{ actor }}/{{ number }} {{ actor }}",
    }

    def convert_braced_template(template: str) -> str:
        if "{{" in template or "{%" in template:
            return template

        def replace_field(text: str) -> str:
            return re.sub(r"\{([A-Za-z0-9_]+)\}", r"{{ \1 }}", text)

        while "{?" in template:
            start = template.find("{?")
            colon = template.find(":", start + 2)
            if colon < 0:
                break
            depth = 0
            end = -1
            for index in range(colon + 1, len(template)):
                if template[index] == "{":
                    depth += 1
                elif template[index] == "}":
                    if depth == 0:
                        end = index
                        break
                    depth -= 1
            if end < 0:
                break
            field = template[start + 2 : colon].strip()
            content = replace_field(template[colon + 1 : end])
            optional = f"{{% if {field} %}}{content}{{% endif %}}"
            template = template[:start] + optional + template[end + 1 :]
        return replace_field(template)

    for key in (
        "folder_name",
        "naming_file",
        "naming_media",
        "update_a_folder",
        "update_b_folder",
        "update_c_filetemplate",
        "update_d_folder",
        "update_titletemplate",
    ):
        value = data.get(key)
        if not isinstance(value, str):
            continue
        data[key] = mapping.get(value, convert_braced_template(value))


def migrate_config_data(data: dict[str, Any]) -> list[str]:
    """
    统一处理配置结构变更.

    所有可恢复的旧配置差异都应在这里归一化，再交给 Pydantic 做强校验。
    """
    warnings: list[str] = []

    for name in ("clean_ext", "clean_name", "clean_contains", "clean_ignore_ext", "clean_ignore_contains"):
        if isinstance(data.get(name), str):
            data[name] = _str_to_list(data[name], "|")

    # Merge the previous test build's keyword list into the existing editable rule.
    # Loading only changes the in-memory model; the original JSON is not overwritten.
    old_keywords = data.pop("garbage_keywords", None)
    if old_keywords is not None:
        contains = _str_to_list(data.get("clean_contains", []), "|")
        keywords = _str_to_list(old_keywords, "|")
        data["clean_contains"] = list(dict.fromkeys(contains + keywords))
        warnings.append("[清理] 已将垃圾黑名单合并到文件名包含规则，完整文件名和排除规则保持原值。")
    enabled = data.get("clean_enable")
    if isinstance(enabled, str):
        enabled = _str_to_list(enabled)
    if isinstance(enabled, list):
        data.setdefault("garbage_enabled", CleanAction.AUTO_CLEAN in enabled)
        enabled = [value for value in enabled if value != CleanAction.AUTO_CLEAN]
        if data.get("garbage_enabled"):
            enabled.append(CleanAction.AUTO_CLEAN)
        data["clean_enable"] = enabled

    data.pop("google_used", None)
    data.pop("google_exclude", None)
    _migrate_tmdb_actor_info(data)
    _migrate_builtin_naming_templates(data)
    _migrate_upscale_options(data)
    _migrate_removed_hd_pic_sources(data)

    if _is_removed_airav_site(data.get("website_single")):
        data["website_single"] = Website.AIRAV_CC.value
    for key, value in list(data.items()):
        if key.startswith("website_") and key != "website_single":
            data[key] = _migrate_site_list(value)

    if isinstance(field_configs := data.get("field_configs"), dict):
        for value in field_configs.values():
            _migrate_field_config_sites(value)
    if isinstance(type_field_configs := data.get("type_field_configs"), dict):
        for field_configs in type_field_configs.values():
            if not isinstance(field_configs, dict):
                continue
            for value in field_configs.values():
                _migrate_field_config_sites(value)

    if "proxy_type" in data:
        data["use_proxy"] = data["proxy_type"] != "no"
    if isinstance(r := data.get("proxy"), str):
        r = r.strip()
        if all(schema not in r for schema in ["http://", "https://", "socks5://", "socks5h://"]):
            data["proxy"] = "http://" + r
    if isinstance(r := data.get("cf_bypass_url"), str):
        r = r.strip().rstrip("/")
        if r and all(schema not in r for schema in ["http://", "https://"]):
            r = "http://" + r
        data["cf_bypass_url"] = r
    if isinstance(r := data.get("cf_bypass_proxy"), str):
        r = r.strip()
        if r and all(schema not in r for schema in ["http://", "https://", "socks4://", "socks5://", "socks5h://"]):
            r = "http://" + r
        data["cf_bypass_proxy"] = r

    if isinstance(r := data.get("nfo_tag_actor_contains"), str):
        data["nfo_tag_actor_contains"] = _str_to_list(r, "|")
    if isinstance(r := data.get("use_database"), int):
        data["use_database"] = bool(r)
    if isinstance(r := data.get("local_library"), str):
        data["local_library"] = _str_to_list(r, ",")

    if isinstance(download_files := data.get("download_files"), str):
        data["download_files"] = [
            item
            for value in _str_to_list(download_files, ",")
            if (item := _migrate_download_file_option(value)) is not None
        ]
    elif isinstance(download_files, list | set):
        data["download_files"] = [
            item for value in download_files if (item := _migrate_download_file_option(value)) is not None
        ]

    if isinstance(translate_config := data.get("translate_config"), dict):
        for removed_key in ("baidu_appid", "baidu_key", "deepl_key", "deeplx_url"):
            translate_config.pop(removed_key, None)
        old_prompt = translate_config.pop("llm_prompt", None)
        if isinstance(old_prompt, str):
            translate_config.setdefault("llm_prompt_title", old_prompt)
            translate_config.setdefault("llm_prompt_outline", old_prompt)
        if "translate_by" in translate_config:
            raw_translate_by = translate_config.get("translate_by")
            if isinstance(raw_translate_by, str):
                raw_translate_by = _str_to_list(raw_translate_by, ",")
            if isinstance(raw_translate_by, list):
                kept = [
                    Translator.LLM.value for item in raw_translate_by if item in (Translator.LLM, Translator.LLM.value)
                ]
                if kept:
                    translate_config["translate_by"] = kept
                else:
                    translate_config["translate_by"] = [Translator.LLM.value]
            else:
                translate_config["translate_by"] = [Translator.LLM.value]
    if isinstance(old_prompt := data.get("llm_prompt"), str):
        translate_config = data.setdefault("translate_config", {})
        if isinstance(translate_config, dict):
            translate_config.setdefault("llm_prompt_title", old_prompt)
            translate_config.setdefault("llm_prompt_outline", old_prompt)

    data["config_version"] = CURRENT_CONFIG_VERSION
    return warnings
