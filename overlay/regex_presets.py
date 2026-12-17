"""Filename presets and local recommendations shared by the UI and rename engine."""

import copy
import re
from collections import Counter
from datetime import datetime
from media_filters import (
    detect_available_languages,
    extract_season_from_path,
    filter_catalog,
    filter_task_files,
    has_smart_rules,
    should_enter_subdir,
)


VIDEO_EXT = r"mp4|mkv|avi|mov|wmv|flv|webm|m4v|ts|m2ts|mpg|mpeg|iso"
SUBTITLE_EXT = r"srt|ass|ssa|sub|idx|vtt|sup"
MEDIA_EXT = rf"{VIDEO_EXT}|{SUBTITLE_EXT}"
AUDIO_EXT = r"mp3|flac|aac|m4a|wav|ogg|opus|wma|ape|aiff|dsf"
ARCHIVE_EXT = r"zip|rar|7z|tar(?:\.(?:gz|bz2|xz))?|tgz|gz|bz2|xz|zst"
DOCUMENT_EXT = r"pdf|epub|mobi|azw3|txt|md|docx?|xlsx?|pptx?"
NUMBER = r"[0-9零〇一二两三四五六七八九十百千]{1,10}"
DATE = r"(?:19|20)\d{2}[.\-/年](?:0?[1-9]|1[0-2])[.\-/月](?:0?[1-9]|[12]\d|3[01])日?"
DATE_COMPACT = r"(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"

_EXPLICIT_TV_RE = re.compile(
    rf"(?i)(?:S\d{{1,2}}[. _-]*E(?:P)?[. _-]*\d{{1,4}}(?!\d)"
    rf"|Season[. _-]*\d{{1,2}}(?!\d).*?E(?:P(?:ISODE)?)?[. _-]*\d{{1,4}}(?!\d)"
    rf"|第\s*{NUMBER}\s*(?:集|话|章)"
    rf"|(?<![a-z0-9])E(?:P(?:ISODE)?)?[. _-]*\d{{1,4}}(?!\d))"
)
_BARE_EPISODE_RE = re.compile(
    r"(?i)(?:^|[\s._\-\[(【])(?<![\s._-][257]\.)(?!(?:264|265)\b)(?P<number>0*\d{1,3})"
    r"(?!\d|\.\d|[pi]|k|bit|fps|hz|ch|季|部|年|月|日|期)(?:[\s._\-\])】]|(?=\.))"
)
_CJK_EPISODE_RE = re.compile(
    r"(?i)(?<=[\u4e00-\u9fff])(?!(?:264|265)\b)(?P<number>0*\d{1,3})"
    r"(?!\d|\.\d|[pi]|k|bit|fps|hz|ch|季|部|年|月|日|期)(?:(?=[\s._\-\])】](?!.*(?<!\d)(?:19|20)\d{2}(?!\d)))|(?=\.[a-z0-9]{2,5}$))"
)
_CODEC_PREFIX_RE = re.compile(
    r"(?i)(?:[hx]\.?26[45]|DDP?\d|AAC|AC3|DTS|TrueHD|Atmos|\d{3,4}p|BluRay|WEB[ ._-]*DL|HDR\d*)"
)


def _preset(key, label, group, example, pattern, replace, priority, family):
    return {"key": key, "label": label, "group": group, "example": example,
            "pattern": pattern, "replace": replace, "priority": priority, "family": family}


# 面向用户的 5 套核心影视预设（简洁、抗混排、开箱即用）
PRESETS = [
    _preset(
        "$TV_AUTO",
        "剧集智能重命名（通用）",
        "剧集 / 动漫 / 儿童",
        "通吃 S01E02 / Season 2 Ep 3 / 第12集 / 中文12 / 01.mp4 → 剧名.S01E02.mkv",
        rf"(?i)^.*?(?:S\d{{1,2}}[. _-]*E(?:P)?[. _-]*\d{{1,4}}(?!\d)"
        rf"|Season[. _-]*\d{{1,2}}(?!\d).*?E(?:P(?:ISODE)?)?[. _-]*\d{{1,4}}(?!\d)"
        rf"|第\s*{NUMBER}\s*(?:集|话|章)"
        rf"|(?<![a-z0-9])E(?:P(?:ISODE)?)?[. _-]*\d{{1,4}}(?!\d)"
        rf"|(?:^|[\s._\-\[(【])(?<![\s._-][257]\.)(?!(?:264|265)\b)0*\d{{1,3}}(?!\d|\.\d|[pi]|k|bit|fps|hz|ch|季|部|年|月|日|期)(?:[\s._\-\])】]|(?=\.))"
        rf"|(?<=[\u4e00-\u9fff])(?!(?:264|265)\b)0*\d{{1,3}}(?!\d|\.\d|[pi]|k|bit|fps|hz|ch|季|部|年|月|日|期)(?:(?=[\s._\-\])】](?!.*(?<!\d)(?:19|20)\d{{2}}(?!\d)))|(?=\.(?:{VIDEO_EXT})$))"
        rf").*\.(?P<ext>{VIDEO_EXT})$",
        "{TASKNAME}.{SEASON}{EPISODE}.{EXT}",
        100,
        "episode",
    ),
    _preset(
        "$VARIETY_AUTO",
        "综艺智能重命名（期数 / 日期）",
        "综艺",
        "通吃 第12期（上） / 2026-11-04（下） → 节目.第12期上.mp4 / 节目.20261104下.mp4",
        rf"(?i)^(?!.*(?:纯享|加更|抢先|预告)).*?(?:第\s*{NUMBER}\s*期|(?<!\d)(?:{DATE}|{DATE_COMPACT})(?!\d)).*\.(?P<ext>{VIDEO_EXT})$",
        "{TASKNAME}.{VARIETY_TAG}{PART_CN}.{EXT}",
        95,
        "variety_auto",
    ),
    _preset(
        "$MOVIE_AUTO",
        "电影与字幕重命名",
        "电影",
        "单部电影及外挂字幕 → 片名.mkv / 片名.zh-CN.srt",
        rf"(?i)^.*\.(?:{MEDIA_EXT})$",
        "{TASKNAME}{LANG_SUFFIX}.{EXT}",
        50,
        "movie",
    ),
    _preset(
        "$MEDIA_KEEP",
        "视频 + 字幕（保留原名）",
        "保留原名",
        "合集 / 多版本 / 不想改名时保留原名，同时带走外挂字幕",
        rf"(?i)^.*\.(?:{MEDIA_EXT})$",
        "",
        20,
        "preserve",
    ),
    _preset(
        "$VIDEO_FILES",
        "仅视频（保留原名）",
        "保留原名",
        "只转存 mp4 / mkv / avi / ts 等视频并保留原文件名",
        rf"(?i)^.*\.(?:{VIDEO_EXT})$",
        "",
        10,
        "preserve",
    ),
]

# 历史预设（后台向下兼容已有任务与自定义配置，不在前端下拉菜单中喧宾夺主）
LEGACY_PRESETS = [
    _preset("$TV_SEASON_EPISODE", "标准季集 S01E02", "剧集", "剧名.S02E03.1080p.mkv",
            rf"(?i)^.*?S(?P<season>\d{{1,2}})[. _-]*E(?:P)?[. _-]*(?P<episode>\d{{1,4}})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 90, "episode"),
    _preset("$TV_SEASON_WORD", "Season / Episode 季集", "剧集", "Season.2.Episode.03.mp4",
            rf"(?i)^.*?Season[. _-]*(?P<season>\d{{1,2}})(?!\d).*?E(?:P(?:ISODE)?)?[. _-]*(?P<episode>\d{{1,4}})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 88, "episode"),
    _preset("$TV_CHINESE_EPISODE", "中文集数 / 话数", "剧集", "第二季第十二集.mp4",
            rf"(?i)^.*?第\s*(?P<episode>{NUMBER})\s*(?:集|话|章).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 86, "episode"),
    _preset("$TV_EPISODE", "E / EP 集数", "剧集", "E29.mkv / 剧名.EP03.mp4",
            rf"(?i)^.*?(?<![a-z0-9])E(?:P(?:ISODE)?)?[. _-]*(?P<episode>\d{{1,4}})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 84, "episode"),
    _preset("$TV_NUMBER", "数字集数 / 动漫编号", "剧集", "01.mp4 / [字幕组]剧名 - 03 [1080p].mkv",
            rf"(?i)^(?:.*?[\s._\-\[(【])?(?P<number>0*\d{{1,3}})(?!\d|[pi])(?:[\s._\-\])】].*)?\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 75, "number"),
    _preset("$VARIETY_EPISODE", "综艺第几期", "综艺", "节目.第十二期（上）.mp4",
            rf"(?i)^(?!.*(?:纯享|加更|抢先|预告)).*?第\s*(?P<episode>{NUMBER})\s*期.*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.第{EPISODE_NUM}期{PART_CN}.{EXT}", 92, "variety"),
    _preset("$VARIETY_DATE", "综艺日期", "综艺", "节目.2026-11-04（下）.mp4",
            rf"(?i)^(?!.*(?:纯享|加更|抢先|预告)).*?(?P<date>{DATE}|{DATE_COMPACT})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{DATE8}{PART_CN}.{EXT}", 65, "date"),
    _preset("$MOVIE_YEAR", "电影年份（保留原名）", "媒体筛选", "电影名.2024.2160p.mkv",
            rf"(?i)^.*?(?<!\d)(?:19|20)\d{{2}}(?!\d).*\.(?:{VIDEO_EXT})$", "", 45, "preserve"),
    _preset("$SUBTITLE_FILES", "字幕文件（保留原名）", "媒体筛选", "srt / ass / vtt / sup",
            rf"(?i)^.*\.(?:{SUBTITLE_EXT})$", "", 10, "preserve"),
    _preset("$AUDIO_FILES", "音频文件（保留原名）", "媒体筛选", "mp3 / flac / m4a / wav",
            rf"(?i)^.*\.(?:{AUDIO_EXT})$", "", 10, "preserve"),
    _preset("$ARCHIVE_FILES", "压缩包（保留原名）", "资料筛选", "zip / rar / 7z / tar.gz",
            rf"(?i)^.*\.(?:{ARCHIVE_EXT})$", "", 10, "preserve"),
    _preset("$DOCUMENT_FILES", "文档 / 电子书（保留原名）", "资料筛选", "pdf / epub / docx / txt",
            rf"(?i)^.*\.(?:{DOCUMENT_EXT})$", "", 10, "preserve"),
    _preset("$TV_REGEX", "旧版剧集规则（兼容）", "兼容", "剧名.S01E01.mp4",
            r".*?(?:([Ss]\d{1,2})|([Ss])eason[\.\-_ ]*(\d{1,2}))?(?:[第EePpXx\.\-\_\( ]{1,2}|^)(\d{1,3})(?!\d).*?\.(mp4|mkv)",
            r"\1\2\3E\4.\5", 5, "legacy"),
]

PRESET_RULES = {
    p["key"]: {"pattern": p["pattern"], "replace": p["replace"]}
    for p in (*LEGACY_PRESETS, *PRESETS)
}

# 精简后的 10 个核心替换变量（零重复，旧变量后台仍全部兼容）
VARIABLES = [
    {"key": "{TASKNAME}", "label": "任务名称", "example": "小城良方"},
    {"key": "{SEASON}", "label": "季号（自动继承目录季号）", "example": "S02，未注明时为 S01"},
    {"key": "{EPISODE}", "label": "集号（补零）", "example": "E03"},
    {"key": "{VARIETY_TAG}", "label": "综艺期号 / 日期", "example": "第12期 或 20261104"},
    {"key": "{DATE8}", "label": "完整日期", "example": "20261104"},
    {"key": "{PART_CN}", "label": "上 / 中 / 下分段", "example": "第3期（上）→ 上"},
    {"key": "{LANG_SUFFIX}", "label": "字幕语言后缀", "example": ".zh-CN / .en（仅字幕生效）"},
    {"key": "{RESOLUTION}", "label": "分辨率", "example": "1080p / 2160p / 4K"},
    {"key": "{STEM}", "label": "原文件名（去后缀）", "example": "剧名.S01E03.1080p"},
    {"key": "{EXT}", "label": "文件后缀", "example": "mkv / mp4 / srt"},
]

EXTRA_VARIABLE_KEYS = (
    "{SEASON}", "{EPISODE}", "{EPISODE_NUM}", "{VARIETY_TAG}",
    "{DATE8}", "{PART_CN}", "{STEM}", "{LANG_SUFFIX}", "{RESOLUTION}",
)


def preset_catalog():
    return {
        "presets": copy.deepcopy(PRESETS),
        "variables": copy.deepcopy(VARIABLES),
        **filter_catalog(),
    }


def chinese_number(value):
    """Read decimal or Chinese episode/season numbers without guessing years."""
    value = str(value or "").strip()
    if value.isdecimal():
        return int(value)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000}
    if not value or any(c not in digits and c not in units for c in value):
        return None
    if not any(c in units for c in value):
        return int("".join(str(digits[c]) for c in value))
    total = pending = 0
    previous_unit = 10000
    for char in value:
        if char in digits:
            pending = digits[char]
        else:
            unit = units[char]
            if unit >= previous_unit:
                return None
            total += (pending or 1) * unit
            pending = 0
            previous_unit = unit
    return total + pending


def _date8(value):
    if not value:
        return ""
    if re.fullmatch(r"\d{8}", value):
        try:
            return datetime.strptime(value, "%Y%m%d").strftime("%Y%m%d")
        except ValueError:
            return ""
    parts = re.findall(r"\d+", value)
    if len(parts) != 3 or len(parts[0]) != 4:
        return ""
    try:
        return datetime(*map(int, parts)).strftime("%Y%m%d")
    except ValueError:
        return ""


def _multiple_episodes(filename):
    return bool(re.search(r"(?i)E\d+(?:[ ._-]*E\d+|[-~]\d+)(?!\d|p)", filename)
                or len(re.findall(rf"第\s*{NUMBER}\s*(?:集|话)", filename)) > 1)


def _extract_bare_episode(filename):
    masked = re.sub(rf"(?<!\d)(?:{DATE}|{DATE_COMPACT})(?!\d)", lambda m: "_" * len(m.group(0)), filename)
    for match in _BARE_EPISODE_RE.finditer(masked):
        prefix = filename[:match.start("number")]
        if _CODEC_PREFIX_RE.search(prefix):
            continue
        if re.search(r"(?i)(?:CD|Part|Disc|Vol)[ ._-]*$", prefix):
            continue
        num = chinese_number(match.group("number"))
        if num is not None and 0 <= num <= 999:
            return num
    cjk_candidates = []
    for match in _CJK_EPISODE_RE.finditer(masked):
        prefix = filename[:match.start("number")]
        if _CODEC_PREFIX_RE.search(prefix):
            continue
        num = chinese_number(match.group("number"))
        if num is not None and 0 <= num <= 999:
            cjk_candidates.append(num)
    if cjk_candidates:
        return cjk_candidates[-1]
    return None


def _has_explicit_episode(filename):
    return bool(_EXPLICIT_TV_RE.search(filename))


def format_regex_variables(filename, taskname="", match=None, subdir_path=""):
    groups = match.groupdict() if match else {}
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    episode = chinese_number(groups.get("episode") or groups.get("number"))
    if groups.get("number") and match:
        prefix = filename[:match.start("number")]
        if _CODEC_PREFIX_RE.search(prefix):
            episode = None
    if episode is None:
        for expression in [
            r"(?i)S\d{1,2}[. _-]*E(?:P)?[. _-]*(\d{1,4})(?!\d)",
            r"(?i)Season[. _-]*\d{1,2}(?!\d).*?E(?:P(?:ISODE)?)?[. _-]*(\d{1,4})(?!\d)",
            rf"第\s*({NUMBER})\s*(?:集|期|话|章)",
            r"(?i)(?<![a-z0-9])E(?:P(?:ISODE)?)?[. _-]*(\d{1,4})(?!\d)",
        ]:
            found = re.search(expression, filename)
            if found:
                episode = chinese_number(found.group(1))
                break
    if episode is None:
        episode = _extract_bare_episode(filename)
    if _multiple_episodes(filename) or (episode is not None and not 0 <= episode <= 9999):
        episode = None

    season = chinese_number(groups.get("season"))
    if season is None:
        for s_expr in (
            r"(?i)S(\d{1,2})[. _-]*E(?:P)?[. _-]*\d{1,4}(?!\d)",
            r"(?i)Season[. _-]*(\d{1,2})(?!\d)",
        ):
            s_found = re.search(s_expr, filename)
            if s_found:
                season = chinese_number(s_found.group(1))
                break
    if season is None:
        season = extract_season_from_path(subdir_path=subdir_path, filename=filename, taskname=taskname)
    season = season if season is not None and 0 <= season <= 99 else 1

    date_match = re.search(rf"(?<!\d)({DATE}|{DATE_COMPACT})(?!\d)", filename)
    date_value = _date8(groups.get("date") or (date_match.group(1) if date_match else ""))

    period_match = re.search(rf"第\s*({NUMBER})\s*期", filename)
    period_num = chinese_number(period_match.group(1)) if period_match else None
    if period_num is not None and 0 <= period_num <= 9999:
        variety_tag = f"第{period_num}期"
    elif date_value:
        variety_tag = date_value
    else:
        variety_tag = ""

    part = ""
    part_match = re.search(rf"(?:第\s*{NUMBER}\s*(?:集|期|话)|{DATE}|{DATE_COMPACT})[ ._\-（(【\[]*([上中下])", filename)
    if part_match:
        part = part_match.group(1)

    lang = ""
    if _kind(filename) == "subtitle":
        lang_match = re.search(
            r"(?i)[. _-](zh[._-](?:cn|tw|hans|hant)|chs|cht|en|eng|ja|jpn|简体|繁体|中文)(?=[. _-]|$)",
            stem,
        )
        if lang_match:
            original = lang_match.group(1).lower().replace("_", "-").replace(".", "-")
            lang = {
                "chs": "zh-CN", "zh-cn": "zh-CN", "zh-hans": "zh-CN", "简体": "zh-CN", "中文": "zh-CN",
                "cht": "zh-TW", "zh-tw": "zh-TW", "zh-hant": "zh-TW", "繁体": "zh-TW",
                "eng": "en", "en": "en", "jpn": "ja", "ja": "ja",
            }.get(original, original)

    resolution = re.search(r"(?i)(?<![a-z0-9])(2160p|1080p|720p|480p|4k|8k)(?![a-z0-9])", filename)
    return {
        "{SEASON}": f"S{season:02d}",
        "{EPISODE}": f"E{episode:02d}" if episode is not None else "",
        "{EPISODE_NUM}": str(episode) if episode is not None else "",
        "{VARIETY_TAG}": variety_tag,
        "{DATE8}": date_value,
        "{PART_CN}": part,
        "{STEM}": stem,
        "{LANG_SUFFIX}": "." + lang if lang else "",
        "{RESOLUTION}": resolution.group(1) if resolution else "",
    }


def _filenames(files):
    if not isinstance(files, list) or len(files) > 2000:
        raise ValueError("文件列表须为数组，最多支持 2000 个文件")
    names = []
    for file in files:
        if isinstance(file, dict):
            if file.get("dir") or file.get("is_dir"):
                continue
            name = file.get("file_name", file.get("name"))
        else:
            name = file
        if not isinstance(name, str) or not name or len(name) > 512:
            raise ValueError("文件名须为非空文本，最长 512 个字符")
        names.append(name)
    return list(dict.fromkeys(names))


def _kind(filename):
    for name, extensions in [("video", VIDEO_EXT), ("subtitle", SUBTITLE_EXT), ("audio", AUDIO_EXT),
                             ("archive", ARCHIVE_EXT), ("document", DOCUMENT_EXT)]:
        if re.search(rf"(?i)\.(?:{extensions})$", filename):
            return name
    return "other"


def preview_rule(files, taskname, definition, rename_class, subdir_path="", task=None):
    names = _filenames(files)
    if not isinstance(definition, dict) or not isinstance(definition.get("pattern", ""), str) or not isinstance(definition.get("replace", ""), str):
        raise ValueError("匹配和替换表达式须为文本")
    pattern, replace = definition.get("pattern", ""), definition.get("replace", "")
    compiled = re.compile(pattern)
    renamer = rename_class()
    renamer.set_taskname(taskname)
    if subdir_path and hasattr(renamer, "set_subdir"):
        renamer.set_subdir(subdir_path)
    allowed_set = None
    if isinstance(task, dict) and has_smart_rules(task):
        allowed_set = set(filter_task_files(names, task, subdir_path=subdir_path))
    previews = []
    for name in names:
        if allowed_set is not None and name not in allowed_set:
            previews.append({"file_name": name, "matched": False, "file_name_re": None, "filtered": True})
            continue
        matched = compiled.search(name)
        new_name = renamer.sub(pattern, replace, name) if matched else None
        previews.append({"file_name": name, "matched": bool(matched), "file_name_re": new_name})
    if re.search(r"\{I+\}", replace):
        timestamps = {file.get("file_name", file.get("name")): file.get("updated_at", 0)
                      for file in files if isinstance(file, dict)}
        matched_previews = [preview for preview in previews if preview["matched"]]
        sortable = [{**preview, "dir": False, "updated_at": timestamps.get(preview["file_name"], 0)}
                    for preview in matched_previews]
        renamer.sort_file_list(sortable)
        for preview, sorted_file in zip(matched_previews, sortable):
            preview["file_name_re"] = sorted_file["file_name_re"]
    outputs = [p["file_name_re"] for p in previews if p["matched"]]
    collision = len(set(outputs)) < len(outputs)
    dir_preview = []
    if isinstance(files, list):
        smart_active = isinstance(task, dict) and has_smart_rules(task)
        for item in files:
            if isinstance(item, dict) and item.get("dir"):
                dname = item.get("file_name", item.get("name"))
                if isinstance(dname, str) and dname:
                    keep = should_enter_subdir(dname, task, subdir_path) if smart_active else True
                    dir_preview.append({"file_name": dname, "matched": bool(keep)})
    return {
        "preview": previews,
        "dir_preview": dir_preview,
        "detected_languages": detect_available_languages(files),
        "matched_count": len(outputs),
        "total_count": len(names),
        "collision": collision,
    }


def recommend_rule(files, taskname, configured_rules, rename_class, hint="", subdir_path="", task=None):
    names = _filenames(files)
    detected_languages = detect_available_languages(files)
    if not names:
        has_dirs = isinstance(files, list) and any(isinstance(f, dict) and f.get("dir") for f in files)
        if has_dirs and isinstance(task, dict) and (task.get("organize_seasons") or task.get("recursive_rename")):
            return {
                "key": None,
                "dirs_only": True,
                "detected_languages": detected_languages,
                "reason": "当前目录含子文件夹，转存时将自动按规则进入子目录处理并归档。",
                "preview": [],
            }
        return {"key": None, "detected_languages": detected_languages, "reason": "请先进入包含文件的目录，再按文件名识别规则。", "preview": []}
    if isinstance(task, dict) and has_smart_rules(task):
        names = filter_task_files(names, task, subdir_path=subdir_path)
        if not names:
            return {"key": None, "detected_languages": detected_languages, "reason": "当前智能筛选条件已排除目录内全部文件，请调整语言或关键词筛选。", "preview": []}
    counts = Counter(_kind(name) for name in names)
    kind = next((item for item in ("video", "subtitle", "audio", "archive", "document") if counts[item]), "other")
    if kind == "other":
        return {"key": None, "detected_languages": detected_languages, "reason": "暂未识别到合适的媒体文件类型，请手动选择规则。", "preview": []}

    video_targets = [name for name in names if _kind(name) == "video"]
    media_targets = [name for name in names if _kind(name) in ("video", "subtitle")]
    targets = video_targets if kind == "video" else [name for name in names if _kind(name) == kind]

    configured_rules = configured_rules if isinstance(configured_rules, dict) else {}
    candidates = copy.deepcopy(PRESETS)
    builtin_keys = set(PRESET_RULES)
    legacy_ignored = {"$TV", "$TV_REGEX", "$BLACK_WORD", "$SHOW_MAGIC", "$TV_MAGIC"}
    for key, definition in configured_rules.items():
        if key not in builtin_keys and key not in legacy_ignored and isinstance(key, str) and isinstance(definition, dict):
            candidates.append({"key": key, "label": key, "group": "自定义规则", "priority": 70,
                               "family": "custom", "pattern": definition.get("pattern", ""),
                               "replace": definition.get("replace", "")})
    ranked = []
    ambiguous = False
    for preset in candidates:
        definition = configured_rules.get(preset["key"], {"pattern": preset.get("pattern", ""), "replace": preset.get("replace", "")})
        if not isinstance(definition, dict) or not definition.get("pattern"):
            continue
        family = preset["family"]

        if family == "movie":
            if hint != "电影" or len(video_targets) != 1:
                continue
            eval_targets = media_targets
        elif preset["key"] == "$MEDIA_KEEP":
            if not media_targets:
                continue
            eval_targets = media_targets
        else:
            eval_targets = targets

        if family == "episode":
            # 综艺期数不按剧集推荐
            if any(re.search(rf"第\s*{NUMBER}\s*期", n) for n in eval_targets):
                continue
            # 电影/综艺任务若无明确 S01E01/第X集/EP 标记，不把裸数字当剧集
            has_explicit = all(_has_explicit_episode(n) for n in eval_targets)
            if hint in ("电影", "综艺") and not has_explicit:
                continue
            if len(eval_targets) == 1 and not has_explicit and hint not in ("电视剧", "动漫", "儿童"):
                if not re.fullmatch(rf"(?i)0*\d{{1,3}}\.(?:{VIDEO_EXT})", eval_targets[0]):
                    continue
        if family == "variety_auto":
            if hint == "电影":
                continue

        try:
            compiled = re.compile(definition["pattern"])
            if family == "custom" and compiled.search(""):
                continue
            result = preview_rule(eval_targets, taskname or "任务名", definition, rename_class, subdir_path=subdir_path)
            expected_names = eval_targets
            if family in ("variety", "date", "variety_auto"):
                expected_names = [name for name in eval_targets if not re.search("纯享|加更|抢先|预告", name)]
            if not expected_names or result["matched_count"] != len(expected_names):
                ambiguous = ambiguous or bool(result["matched_count"])
                continue
            if result["collision"]:
                ambiguous = True
                continue
            matched_names = [n for n in eval_targets if compiled.search(n)]
            if family in ("episode", "number", "variety"):
                if any(not format_regex_variables(n, taskname, compiled.search(n), subdir_path=subdir_path)["{EPISODE}"] for n in matched_names):
                    continue
            if family == "variety_auto":
                # 仅在确实出现「第X期」或综艺日期（且在有 hint="综艺" 或确实包含日期/期数时）推荐
                if any(not format_regex_variables(n, taskname, compiled.search(n), subdir_path=subdir_path)["{VARIETY_TAG}"] for n in matched_names):
                    continue
                if hint not in ("综艺",) and not any(re.search(rf"第\s*{NUMBER}\s*期", n) for n in matched_names):
                    # 没标注综艺且只有日期的普通视频，仅当全部都是日期格式时才按综艺日期处理
                    pass
            if family == "date" and any(not format_regex_variables(n, taskname, compiled.search(n), subdir_path=subdir_path)["{DATE8}"] for n in matched_names):
                continue
            if any(re.search(r"\{[A-Z_]+\}", p["file_name_re"] or "") for p in result["preview"] if p["matched"]):
                continue
        except (re.error, ValueError, TypeError, IndexError):
            continue
        priority = preset["priority"]
        if preset["key"] in builtin_keys and definition != PRESET_RULES[preset["key"]]:
            priority = 70
        ranked.append((priority, result["matched_count"], preset, definition, result))

    if not ranked:
        return {"key": None, "detected_languages": detected_languages, "reason": "没有可完整匹配这些文件且避免重名的规则，请手动选择。", "preview": []}
    ranked.sort(key=lambda candidate: (candidate[0], candidate[1]), reverse=True)
    _, _, preset, definition, result = ranked[0]
    reasons = {
        "episode": "识别到剧集集号，将统一命名为「任务名.SXXEXX」并自动补零。",
        "number": "识别到数字集数，统一命名并补零。",
        "variety": "识别到综艺期数，可保留上、中、下分段。",
        "variety_auto": "识别到综艺期数或日期，将统一命名并保留上、中、下分段。",
        "date": "识别到完整日期，统一为年月日格式。",
        "movie": "识别为单部电影及字幕，将按任务名统一命名并保留字幕语言后缀。",
        "custom": "自定义规则可匹配这些文件且不会重名。",
        "preserve": "保留原文件名（仅筛选媒体文件）。",
    }
    reason = reasons.get(preset["family"], "已匹配推荐规则。")
    if preset["family"] in ("variety", "date", "variety_auto") and result["matched_count"] < len(targets):
        reason += " 已自动排除纯享、加更、抢先与预告。"
    if preset["family"] == "preserve" and ambiguous:
        reason = "检测到多版本或复合集数，为避免重名已选择保留原名。"
    if not taskname and definition.get("replace"):
        reason += " 未填写任务名，预览暂用“任务名”。"
    return {
        "key": preset["key"],
        "label": preset["label"],
        "group": preset["group"],
        "definition": copy.deepcopy(definition),
        "reason": reason,
        "file_kind": kind,
        "detected_languages": detected_languages,
        "matched_count": result["matched_count"],
        "total_count": len(names),
        "preview": [p for p in result["preview"] if p["matched"]][:4],
    }
