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
AUDIO_EXT = r"mp3|flac|aac|m4a|wav|ogg|opus|wma|ape|aiff|dsf"
ARCHIVE_EXT = r"zip|rar|7z|tar(?:\.(?:gz|bz2|xz))?|tgz|gz|bz2|xz|zst"
DOCUMENT_EXT = r"pdf|epub|mobi|azw3|txt|md|docx?|xlsx?|pptx?"
NUMBER = r"[0-9零〇一二两三四五六七八九十百千]{1,10}"
DATE = r"(?:19|20)\d{2}[.\-/年](?:0?[1-9]|1[0-2])[.\-/月](?:0?[1-9]|[12]\d|3[01])日?"
DATE_COMPACT = r"(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"


def _preset(key, label, group, example, pattern, replace, priority, family):
    return {"key": key, "label": label, "group": group, "example": example,
            "pattern": pattern, "replace": replace, "priority": priority, "family": family}


PRESETS = [
    _preset("$TV_SEASON_EPISODE", "标准季集 S01E02", "剧集", "剧名.S02E03.1080p.mkv",
            rf"(?i)^.*?S(?P<season>\d{{1,2}})[. _-]*E(?:P)?[. _-]*(?P<episode>\d{{1,4}})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 100, "episode"),
    _preset("$TV_SEASON_WORD", "Season / Episode 季集", "剧集", "Season.2.Episode.03.mp4",
            rf"(?i)^.*?Season[. _-]*(?P<season>\d{{1,2}})(?!\d).*?E(?:P(?:ISODE)?)?[. _-]*(?P<episode>\d{{1,4}})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 95, "episode"),
    _preset("$TV_CHINESE_EPISODE", "中文集数 / 话数", "剧集", "第二季第十二集.mp4",
            rf"(?i)^.*?第\s*(?P<episode>{NUMBER})\s*(?:集|话|章).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 90, "episode"),
    _preset("$TV_EPISODE", "E / EP 集数", "剧集", "E29.mkv / 剧名.EP03.mp4",
            rf"(?i)^.*?(?<![a-z0-9])E(?:P(?:ISODE)?)?[. _-]*(?P<episode>\d{{1,4}})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 85, "episode"),
    _preset("$TV_NUMBER", "数字集数 / 动漫编号", "剧集", "01.mp4 / [字幕组]剧名 - 03 [1080p].mkv",
            rf"(?i)^(?:.*?[\s._\-\[(【])?(?P<number>0*\d{{1,3}})(?!\d|[pi])(?:[\s._\-\])】].*)?\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{SEASON}{EPISODE}.{EXT}", 75, "number"),
    _preset("$VARIETY_EPISODE", "综艺第几期", "综艺", "节目.第十二期（上）.mp4",
            rf"(?i)^(?!.*(?:纯享|加更|抢先|预告)).*?第\s*(?P<episode>{NUMBER})\s*期.*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.第{EPISODE_NUM}期{PART_CN}.{EXT}", 94, "variety"),
    _preset("$VARIETY_DATE", "综艺日期", "综艺", "节目.2026-11-04（下）.mp4",
            rf"(?i)^(?!.*(?:纯享|加更|抢先|预告)).*?(?P<date>{DATE}|{DATE_COMPACT})(?!\d).*\.(?P<ext>{VIDEO_EXT})$",
            "{TASKNAME}.{DATE8}{PART_CN}.{EXT}", 65, "date"),
    _preset("$MOVIE_YEAR", "电影年份（保留原名）", "媒体筛选", "电影名.2024.2160p.mkv",
            rf"(?i)^.*?(?<!\d)(?:19|20)\d{{2}}(?!\d).*\.(?:{VIDEO_EXT})$", "", 45, "preserve"),
    _preset("$VIDEO_FILES", "视频文件（保留原名）", "媒体筛选", "mp4 / mkv / avi / ts",
            rf"(?i)^.*\.(?:{VIDEO_EXT})$", "", 10, "preserve"),
    _preset("$SUBTITLE_FILES", "字幕文件（保留原名）", "媒体筛选", "srt / ass / vtt / sup",
            rf"(?i)^.*\.(?:{SUBTITLE_EXT})$", "", 10, "preserve"),
    _preset("$AUDIO_FILES", "音频文件（保留原名）", "媒体筛选", "mp3 / flac / m4a / wav",
            rf"(?i)^.*\.(?:{AUDIO_EXT})$", "", 10, "preserve"),
    _preset("$ARCHIVE_FILES", "压缩包（保留原名）", "资料筛选", "zip / rar / 7z / tar.gz",
            rf"(?i)^.*\.(?:{ARCHIVE_EXT})$", "", 10, "preserve"),
    _preset("$DOCUMENT_FILES", "文档 / 电子书（保留原名）", "资料筛选", "pdf / epub / docx / txt",
            rf"(?i)^.*\.(?:{DOCUMENT_EXT})$", "", 10, "preserve"),
]

PRESET_RULES = {p["key"]: {"pattern": p["pattern"], "replace": p["replace"]} for p in PRESETS}
VARIABLES = [
    {"key": "{TASKNAME}", "label": "任务名称", "example": "小城良方"},
    {"key": "{SEASON}", "label": "季号（补零）", "example": "S02，未注明时为 S01"},
    {"key": "{EPISODE}", "label": "集号（补零）", "example": "E03"},
    {"key": "{EPISODE_NUM}", "label": "集数 / 期数数字", "example": "3，中文数字也可识别"},
    {"key": "{DATE8}", "label": "完整日期", "example": "20261104"},
    {"key": "{PART_CN}", "label": "上 / 中 / 下", "example": "第3期（上）→ 上"},
    {"key": "{STEM}", "label": "原文件名（去后缀）", "example": "剧名.S01E03.1080p"},
    {"key": "{LANG_SUFFIX}", "label": "字幕语言后缀", "example": ".zh-CN / .en"},
    {"key": "{RESOLUTION}", "label": "分辨率", "example": "1080p / 2160p / 4K"},
    {"key": "{YEAR}", "label": "年份", "example": "2026"},
    {"key": "{DATE}", "label": "日期（原有规则）", "example": "兼容原有日期识别"},
    {"key": "{S}", "label": "季数（原有规则）", "example": "2"},
    {"key": "{SXX}", "label": "季号（原有规则）", "example": "S02"},
    {"key": "{E}", "label": "集数（原有规则）", "example": "03"},
    {"key": "{PART}", "label": "分段（原有规则）", "example": "上 / 下 / 一 / 二"},
    {"key": "{VER}", "label": "版本名称", "example": "导演剪辑版"},
    {"key": "{CHINESE}", "label": "中文名称片段", "example": "文件名中的中文文字"},
    {"key": "{EXT}", "label": "文件后缀", "example": "mkv / mp4 / srt"},
    {"key": "{I}", "label": "顺序编号", "example": "1；已有文件时按目录编号顺延"},
    {"key": "{II}", "label": "两位顺序编号", "example": "01；已有文件时按目录编号顺延"},
    {"key": "{III}", "label": "三位顺序编号", "example": "001；已有文件时按目录编号顺延"},
]
EXTRA_VARIABLE_KEYS = ("{SEASON}", "{EPISODE}", "{EPISODE_NUM}", "{DATE8}",
                       "{PART_CN}", "{STEM}", "{LANG_SUFFIX}", "{RESOLUTION}")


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


def format_regex_variables(filename, taskname="", match=None, subdir_path=""):
    groups = match.groupdict() if match else {}
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    episode = chinese_number(groups.get("episode") or groups.get("number"))
    if groups.get("number") and match:
        prefix = filename[:match.start("number")]
        if re.search(r"(?i)(?:[hx]26[45]|DDP?\d|AAC|AC3|\d{3,4}p|BluRay|WEB[ ._-]*DL)", prefix):
            episode = None
    if episode is None:
        for expression in [r"(?i)(?<![a-z0-9])E(?:P(?:ISODE)?)?[ ._-]*(\d{1,4})(?!\d)",
                           rf"第\s*({NUMBER})\s*(?:集|期|话)", r"^(0*\d{1,3})\."]:
            found = re.search(expression, filename)
            if found:
                episode = chinese_number(found.group(1))
                break
    if _multiple_episodes(filename) or (episode is not None and not 0 <= episode <= 9999):
        episode = None
    season = chinese_number(groups.get("season"))
    if season is None:
        season = extract_season_from_path(subdir_path=subdir_path, filename=filename, taskname=taskname)
    season = season if season is not None and 0 <= season <= 99 else 1
    date_match = re.search(rf"(?<!\d)({DATE}|{DATE_COMPACT})(?!\d)", filename)
    date_value = _date8(groups.get("date") or (date_match.group(1) if date_match else ""))
    part = ""
    part_match = re.search(rf"(?:第\s*{NUMBER}\s*(?:集|期|话)|{DATE}|{DATE_COMPACT})[ ._\-（(【\[]*([上中下])", filename)
    if part_match:
        part = part_match.group(1)
    lang_match = re.search(r"(?i)[. _-](zh[._-](?:cn|tw|hans|hant)|chs|cht|en|eng|ja|jpn|简体|繁体|中文)(?=[. _-]|$)", stem)
    lang = ""
    if lang_match:
        original = lang_match.group(1).lower().replace("_", "-").replace(".", "-")
        lang = {"chs": "zh-CN", "zh-cn": "zh-CN", "zh-hans": "zh-CN", "简体": "zh-CN", "中文": "zh-CN",
                "cht": "zh-TW", "zh-tw": "zh-TW", "zh-hant": "zh-TW", "繁体": "zh-TW",
                "eng": "en", "en": "en", "jpn": "ja", "ja": "ja"}.get(original, original)
    resolution = re.search(r"(?i)(?<![a-z0-9])(2160p|1080p|720p|480p|4k|8k)(?![a-z0-9])", filename)
    return {"{SEASON}": f"S{season:02d}", "{EPISODE}": f"E{episode:02d}" if episode is not None else "",
            "{EPISODE_NUM}": str(episode) if episode is not None else "", "{DATE8}": date_value,
            "{PART_CN}": part, "{STEM}": stem, "{LANG_SUFFIX}": "." + lang if lang else "",
            "{RESOLUTION}": resolution.group(1) if resolution else ""}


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
    kind = next((item for item in ("video", "audio", "subtitle", "archive", "document") if counts[item]), "other")
    if kind == "other":
        return {"key": None, "reason": "暂未识别到合适的文件类型，请手动选择规则。", "preview": []}
    targets = [name for name in names if _kind(name) == kind]
    configured_rules = configured_rules if isinstance(configured_rules, dict) else {}
    candidates = copy.deepcopy(PRESETS)
    builtin_keys = set(PRESET_RULES)
    for key, definition in configured_rules.items():
        if key not in builtin_keys and isinstance(key, str) and isinstance(definition, dict):
            if key in {"$TV", "$TV_REGEX", "$BLACK_WORD", "$SHOW_MAGIC", "$TV_MAGIC"}:
                continue
            candidates.append({"key": key, "label": key, "group": "已有规则", "priority": 70,
                               "family": "custom", "pattern": definition.get("pattern", ""),
                               "replace": definition.get("replace", "")})
    ranked = []
    ambiguous = False
    for preset in candidates:
        definition = configured_rules.get(preset["key"], {"pattern": preset.get("pattern", ""), "replace": preset.get("replace", "")})
        if not isinstance(definition, dict) or not definition.get("pattern"):
            continue
        family = preset["family"]
        if hint == "电影" and family in ("number", "date"):
            continue
        if family == "number" and len(targets) == 1 and hint not in ("电视剧", "动漫", "儿童"):
            if not re.fullmatch(rf"(?i)0*\d{{1,3}}\.(?:{VIDEO_EXT})", targets[0]):
                continue
        if preset["key"] == "$MOVIE_YEAR" and any(re.search(r"(?i)S\d{1,2}[ ._-]*E\d+|(?<![a-z])EP?\d+|第.*[集话期]", n) for n in targets):
            continue
        try:
            compiled = re.compile(definition["pattern"])
            if family == "custom" and compiled.search(""):
                continue
            result = preview_rule(targets, taskname or "任务名", definition, rename_class, subdir_path=subdir_path)
            expected_names = targets
            if family in ("variety", "date"):
                expected_names = [name for name in targets if not re.search("纯享|加更|抢先|预告", name)]
            if not expected_names or result["matched_count"] != len(expected_names):
                ambiguous = ambiguous or bool(result["matched_count"])
                continue
            if result["collision"]:
                ambiguous = True
                continue
            matched_names = [n for n in targets if compiled.search(n)]
            if family in ("episode", "number", "variety"):
                if any(not format_regex_variables(n, taskname, compiled.search(n), subdir_path=subdir_path)["{EPISODE}"] for n in matched_names):
                    continue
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
        return {"key": None, "reason": "没有可完整匹配这些文件且避免重名的规则，请手动选择。", "preview": []}
    ranked.sort(key=lambda candidate: (candidate[0], candidate[1]), reverse=True)
    _, _, preset, definition, result = ranked[0]
    reasons = {"episode": "识别到季号或集号，统一命名并补零。", "number": "识别到数字集数，统一命名并补零。",
               "variety": "识别到综艺期数，可保留上、中、下。", "date": "识别到完整日期，统一为年月日格式。",
               "custom": "现有规则可以匹配这些文件且不会产生重复文件名。", "preserve": "按文件类型筛选，保留原文件名。"}
    reason = reasons[preset["family"]]
    if preset["family"] in ("variety", "date") and result["matched_count"] < len(targets):
        reason += " 按规则排除纯享、加更、抢先或预告文件。"
    if preset["family"] == "preserve" and ambiguous:
        reason = "文件格式混合或改名会重名，选择按类型筛选并保留原名。"
    if not taskname and definition.get("replace"):
        reason += " 未填写任务名，预览暂用“任务名”。"
    return {"key": preset["key"], "label": preset["label"], "group": preset["group"],
            "definition": copy.deepcopy(definition), "reason": reason, "file_kind": kind,
            "matched_count": result["matched_count"], "total_count": len(names),
            "preview": [p for p in result["preview"] if p["matched"]][:4]}
