"""Smart dynamic filtering, multi-season helpers, and nas-hub webhook support."""

import os
import re
import requests

VIDEO_EXT_RE = re.compile(
    r"(?i)\.(?:mp4|mkv|avi|mov|wmv|flv|webm|m4v|ts|m2ts|mpg|mpeg|iso)$"
)
SUBTITLE_EXT_RE = re.compile(r"(?i)\.(?:srt|ass|ssa|sub|idx|vtt|sup)$")

CHINESE_NUM_CHARS = r"0-9零〇一二两三四五六七八九十百千"

# Strip subtitle language annotations before inspecting audio language tags,
# so e.g. "日剧.S01E01.中文字幕.mkv", "中英双语字幕版", or "简体中文" is not misclassified as Mandarin/English audio.
SUBTITLE_TAG_RE = re.compile(
    r"(?i)(?:简繁|简体|繁体|中英|中日|中韩|粤中|中文|国语|粤语|日语|日文|英语|英文|韩语|韩文|双语|多语|中|英|日|韩)?"
    r"(?:双语|双字|内嵌|内封|外挂|特效|硬|软|官方|繁中|简中)?(?:字幕|中字|双字)"
    r"|(?:简体|繁体|简繁)中文"
)

LANG_PRESETS = [
    {
        "key": "mandarin",
        "label": "仅国语 / 普通话",
        "tokens": ["国语", "国配", "中配", "普通话", "国音", "中文配音", "中文版", "中文", "中音", "汉语", "mandarin", "cmn"],
    },
    {
        "key": "cantonese",
        "label": "仅粤语",
        "tokens": ["粤语", "粤配", "港版", "粤音", "广东话", "cantonese", "yue"],
    },
    {
        "key": "japanese",
        "label": "仅日语 / 原声",
        "tokens": ["日语", "日配", "日音", "日版", "原声", "原音", "japanese", "jpn"],
    },
    {
        "key": "english",
        "label": "仅英语",
        "tokens": ["英语", "英配", "英音", "英文配音", "英文版", "english", "eng"],
    },
    {
        "key": "korean",
        "label": "仅韩语",
        "tokens": ["韩语", "韩配", "韩音", "韩版", "korean", "kor"],
    },
]

LANG_KEY_SET = {item["key"] for item in LANG_PRESETS}

_COMPOUND_LANG_PATTERNS = [
    (re.compile(r"(?i)国粤|粤国"), {"mandarin", "cantonese"}),
    (re.compile(r"(?i)国英|英中|国语英语|普通话英语|中英配音|中英双音"), {"mandarin", "english"}),
    (re.compile(r"(?i)国日|日国|中日双音|中日配音|国语日语"), {"mandarin", "japanese"}),
    (re.compile(r"(?i)国韩|韩国双音|国语韩语"), {"mandarin", "korean"}),
    (re.compile(r"(?i)粤英|英粤"), {"cantonese", "english"}),
    (re.compile(r"(?i)粤日|日粤"), {"cantonese", "japanese"}),
]

_MULTI_AUDIO_RE = re.compile(r"(?i)双音轨|多音轨|双语版|双语配音|multi[\s._-]?audio|dual[\s._-]?audio")

_TOKEN_PATTERNS = {}
for _preset in LANG_PRESETS:
    parts = []
    for _tok in _preset["tokens"]:
        if _tok.isascii():
            parts.append(rf"(?<![a-z0-9]){re.escape(_tok)}(?![a-z0-9])")
        else:
            parts.append(re.escape(_tok))
    _TOKEN_PATTERNS[_preset["key"]] = re.compile(r"(?i)(?:" + "|".join(parts) + r")")

EXTRAS_CN_RE = re.compile(
    r"(?:预告|先导|花絮|特辑|彩蛋|纯享|加更|宣传片|访谈|幕后|抢先|看点|剧照|片花|定档|"
    r"超前企划|训练室|蒸蒸日上|关注公众号|扫码|防失联|广告|福利|说明\.txt|必看\.txt)"
)
EXTRAS_EN_RE = re.compile(
    r"(?i)(?<![a-z0-9])(?:ncop|nced|op|ed|pv|cm|trailer|teaser|sample|featurette|promo|extras|bonus|behind[\s._-]?the[\s._-]?scenes)(?![a-z0-9])"
)

_SEASON_RES = [
    re.compile(r"(?i)s0*(\d{1,2})[. _-]*e(?:p)?[. _-]*\d{1,4}(?!\d)"),
    re.compile(r"(?i)(?<![a-z])s(?:eason)?[\s._-]*0*(\d{1,2})(?![0-9])"),
    re.compile(rf"第\s*([{CHINESE_NUM_CHARS}]{{1,6}})\s*[季部]"),
    re.compile(r"(?i)(?<![0-9])(\d{1,2})(?:st|nd|rd|th)[\s._-]*season(?![a-z])"),
]

_EXPLICIT_SEASON_RANGE_RE = re.compile(
    rf"(?i)(?:(?<![a-z])s(?:eason)?[\s._-]*0*\d{{1,2}}\s*[-~～至到]\s*s?(?:eason)?[\s._-]*0*\d{{1,2}}"
    rf"|第?\s*[{CHINESE_NUM_CHARS}]{{1,4}}\s*[-~～至到]\s*[{CHINESE_NUM_CHARS}]{{1,4}}\s*[季部])"
)
_SEASON_RANGE_RE = re.compile(r"\d+\s*[-~～至到]\s*\d+")
_FOLDER_EPISODE_COUNT_RE = re.compile(
    r"(?i)(?:更新至|更新到|更至|更到|全|共|第|ep|e)\s*0*\d{1,4}\s*"
    r"(?:[\(（\[]?(?:国语|粤语|英语|日语|韩语|中文|双语|高清|完结|全集|合集|版)+[\)）\]]?)*$"
)
_FOLDER_TRAILING_SEASON_RE = re.compile(
    r"(?i)(?<![0-9a-z\-~～/全更至到共第(（\[【])0*([1-9]|[12]\d|30)(?![0-9a-z.\-~～集话期年月日)）\]】])"
    r"(?:\s*[\(（\[]?(?:国语|粤语|英语|日语|韩语|中文|双语|高清|完结|全集|合集|版)+[\)）\]]?)*$"
)

_EPISODE_RES = [
    re.compile(r"(?i)(?<![a-z0-9])s\d{1,2}[\s._-]*e(?:p)?[\s._-]*0*(\d{1,4})(?!\d)"),
    re.compile(r"(?i)(?<![a-z0-9])e(?:p(?:isode)?)?[\s._-]*0*(\d{1,4})(?!\d)"),
    re.compile(rf"第\s*([{CHINESE_NUM_CHARS}]{{1,10}})\s*(?:集|话|章|期)"),
    re.compile(r"(?i)^(?:.*?[\s._\-\[(\【])?0*(\d{1,3})(?!\d|[pi])(?:[\s._\-\])\】].*)?\.[a-z0-9]{2,5}$"),
    re.compile(r"(?i)^.*[\u4e00-\u9fff]0*(\d{1,3})(?!\d|[pi]|k|季|部|年|月|日|期)\.[a-z0-9]{2,5}$"),
]


def _chinese_number(value):
    value = str(value or "").strip()
    if not value:
        return None
    if value.isdecimal():
        return int(value)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000}
    if any(c not in digits and c not in units for c in value):
        return None
    if not any(c in units for c in value):
        return int("".join(str(digits[c]) for c in value))
    total = pending = 0
    previous_unit = 10000
    for ch in value:
        if ch in digits:
            pending = digits[ch]
        else:
            unit = units[ch]
            if unit >= previous_unit:
                return None
            total += (pending or 1) * unit
            pending = 0
            previous_unit = unit
    return total + pending


def filter_catalog():
    """Return UI metadata for language presets and smart filter options."""
    return {
        "languages": [{"key": p["key"], "label": p["label"]} for p in LANG_PRESETS],
    }


def normalize_lang_prefer(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("lang_prefer 须为文本")
    cleaned = value.strip().lower()
    if not cleaned:
        return ""
    aliases = {
        "国语": "mandarin", "普通话": "mandarin", "中配": "mandarin", "国配": "mandarin",
        "粤语": "cantonese", "粤配": "cantonese", "港版": "cantonese",
        "日语": "japanese", "原声": "japanese", "原音": "japanese", "日配": "japanese",
        "英语": "english", "英配": "english",
        "韩语": "korean", "韩配": "korean",
    }
    return aliases.get(cleaned, cleaned)


def detect_languages(text):
    """Return (set_of_lang_keys, is_generic_multi_audio) detected from a file or folder name."""
    if not text:
        return set(), False
    cleaned = SUBTITLE_TAG_RE.sub(" ", str(text))
    found = set()
    for pat, langs in _COMPOUND_LANG_PATTERNS:
        if pat.search(cleaned):
            found.update(langs)
    for key, pat in _TOKEN_PATTERNS.items():
        if pat.search(cleaned):
            found.add(key)
    is_multi = bool(_MULTI_AUDIO_RE.search(cleaned))
    if not found and re.search(r"双语", cleaned):
        is_multi = True
    return found, is_multi


def detect_available_languages(files):
    """Return ordered language keys present across filenames/folders in a directory."""
    if not isinstance(files, (list, tuple)):
        return []
    found = set()
    for item in files:
        name = item.get("file_name") if isinstance(item, dict) else item
        if not isinstance(name, str) or not name.strip():
            continue
        langs, _ = detect_languages(name)
        found.update(langs)
    return [preset["key"] for preset in LANG_PRESETS if preset["key"] in found]


def is_extra_or_junk(name):
    if not name:
        return False
    text = str(name)
    return bool(EXTRAS_CN_RE.search(text) or EXTRAS_EN_RE.search(text))


def parse_keywords(raw):
    if not raw:
        return []
    if isinstance(raw, list):
        items = raw
    else:
        items = re.split(r"[|,，;；\n]+", str(raw))
    return [item.strip() for item in items if str(item).strip()]


def matches_keywords(text, raw_keywords):
    keywords = parse_keywords(raw_keywords)
    if not keywords:
        return False
    haystack = str(text or "")
    haystack_lower = haystack.lower()
    for kw in keywords:
        if kw.lower() in haystack_lower:
            return True
        try:
            if re.search(kw, haystack, re.IGNORECASE):
                return True
        except re.error:
            pass
    return False


def extract_season_from_text(text):
    if not text:
        return None
    raw = str(text)
    if _EXPLICIT_SEASON_RANGE_RE.search(raw):
        return None
    for pat in _SEASON_RES:
        m = pat.search(raw)
        if m:
            num = _chinese_number(m.group(1))
            if num is not None and 0 <= num <= 99:
                return num
    return None


def _extract_season_from_folder(seg, taskname=""):
    """Extract season from a folder name, supporting explicit season tags and trailing numbers like 小猪佩奇8."""
    cleaned = str(seg or "").strip()
    if not cleaned:
        return None
    if _EXPLICIT_SEASON_RANGE_RE.search(cleaned):
        return None
    s = extract_season_from_text(cleaned)
    if s is not None:
        return s
    if taskname and cleaned.lower() == str(taskname).strip().lower():
        return None
    if _SEASON_RANGE_RE.search(cleaned):
        return None
    if _FOLDER_EPISODE_COUNT_RE.search(cleaned):
        return None
    m = _FOLDER_TRAILING_SEASON_RE.search(cleaned)
    if m:
        num = _chinese_number(m.group(1))
        if num is not None and 1 <= num <= 30:
            return num
    return None


def extract_season_from_path(subdir_path="", filename="", taskname=""):
    """Extract season number with priority: filename -> deepest subdir -> taskname.

    When an explicit multi-season folder (Season >= 2, e.g. S2 / Season 02 / 第二季)
    contains a file stamped with default S01 (common uploader/crawler typo like
    S2/S01E20 4K.mp4), trust the explicit subdir season instead of misplacing it into S01.
    """
    file_season = extract_season_from_text(filename) if filename else None
    subdir_season = None
    if subdir_path:
        segments = [seg for seg in str(subdir_path).replace("\\", "/").split("/") if seg.strip()]
        for seg in reversed(segments):
            s = _extract_season_from_folder(seg, taskname=taskname)
            if s is not None:
                subdir_season = s
                break
    if subdir_season is not None and subdir_season > 1 and file_season == 1:
        return subdir_season
    if file_season is not None:
        return file_season
    if subdir_season is not None:
        return subdir_season
    if taskname:
        s = extract_season_from_text(taskname)
        if s is not None:
            return s
    return None


def extract_episode_key(filename, subdir_path="", taskname=""):
    """Return (season_int, episode_int) for deduplicating sibling variants, or None."""
    if not filename:
        return None
    ep = None
    for pat in _EPISODE_RES:
        m = pat.search(filename)
        if m:
            ep = _chinese_number(m.group(1))
            if ep is not None and 0 <= ep <= 9999:
                break
            ep = None
    if ep is None:
        return None
    season = extract_season_from_path(subdir_path, filename, taskname)
    return (season if season is not None else 1, ep)


def has_smart_rules(task):
    if not isinstance(task, dict):
        return False
    return bool(
        normalize_lang_prefer(task.get("lang_prefer", ""))
        or task.get("exclude_extras")
        or str(task.get("include_keywords", "") or "").strip()
        or str(task.get("exclude_keywords", "") or "").strip()
        or str(task.get("dir_exclude", "") or "").strip()
        or task.get("organize_seasons")
        or task.get("recursive_rename")
    )


def validate_task_filters(task):
    if not isinstance(task, dict):
        raise ValueError("任务须为对象")
    normalize_lang_prefer(task.get("lang_prefer", ""))
    for bool_key in ("exclude_extras", "organize_seasons", "recursive_rename"):
        if bool_key in task and task[bool_key] is not None and not isinstance(task[bool_key], bool):
            raise ValueError(f"{bool_key} 须为布尔值")
    for str_key in ("include_keywords", "exclude_keywords", "dir_exclude"):
        if str_key in task and task[str_key] is not None and not isinstance(task[str_key], str):
            raise ValueError(f"{str_key} 须为文本")


def should_enter_subdir(dir_name, task, subdir_path=""):
    """Determine whether a share subdirectory should be traversed under smart rules."""
    if not dir_name:
        return False
    if task.get("exclude_extras") and is_extra_or_junk(dir_name):
        return False
    if task.get("dir_exclude") and matches_keywords(dir_name, task.get("dir_exclude")):
        return False
    if task.get("exclude_keywords") and matches_keywords(dir_name, task.get("exclude_keywords")):
        return False
    lang_prefer = normalize_lang_prefer(task.get("lang_prefer", ""))
    if lang_prefer:
        dir_langs, is_multi = detect_languages(dir_name)
        if lang_prefer in LANG_KEY_SET:
            if dir_langs and lang_prefer not in dir_langs and not is_multi:
                return False
        else:
            # Custom language keyword: if folder declares a known language without matching custom keyword, skip it
            if dir_langs and not matches_keywords(dir_name, lang_prefer) and not is_multi:
                return False
    update_subdir = task.get("update_subdir", "")
    if update_subdir:
        try:
            if not re.search(update_subdir, dir_name):
                return False
        except re.error:
            return False
    return True


def _resolution_score(name):
    lower = name.lower()
    if "2160p" in lower or "4k" in lower or "uhd" in lower:
        return 40
    if "1080p" in lower:
        return 30
    if "720p" in lower:
        return 20
    return 10


def _ext_score(name):
    lower = name.lower()
    if lower.endswith(".mkv"):
        return 2
    if lower.endswith(".mp4"):
        return 1
    return 0


def _file_name_of(item):
    if isinstance(item, dict):
        return item.get("file_name") or item.get("name") or ""
    return str(item)


def _is_dir_of(item):
    return isinstance(item, dict) and bool(item.get("dir") or item.get("is_dir"))


def filter_task_files(files, task, subdir_path=""):
    """Apply dynamic task filters (extras, keywords, language preference) to a file list.

    Preserves directory entries untouched (handled by should_enter_subdir) and returns
    filtered items in their original order.
    """
    if not isinstance(task, dict) or not files:
        return list(files)

    exclude_extras = bool(task.get("exclude_extras"))
    include_kw = str(task.get("include_keywords", "") or "").strip()
    exclude_kw = str(task.get("exclude_keywords", "") or "").strip()
    lang_prefer = normalize_lang_prefer(task.get("lang_prefer", ""))
    taskname = str(task.get("taskname", "") or "")

    if not (exclude_extras or include_kw or exclude_kw or lang_prefer):
        return list(files)

    subdir_langs, subdir_multi = detect_languages(subdir_path)
    stage1 = []

    for item in files:
        if _is_dir_of(item):
            stage1.append(item)
            continue
        name = _file_name_of(item)
        full_ctx = f"{subdir_path}/{name}" if subdir_path else name
        if exclude_extras and is_extra_or_junk(name):
            continue
        if exclude_kw and matches_keywords(name, exclude_kw):
            continue
        if include_kw and not matches_keywords(full_ctx, include_kw):
            continue
        stage1.append(item)

    if not lang_prefer:
        return stage1

    # Language preference pass with smart dual-audio & sibling-episode deduplication
    file_meta = []
    explicit_preferred_episodes = set()
    is_known_lang = lang_prefer in LANG_KEY_SET

    for idx, item in enumerate(stage1):
        if _is_dir_of(item):
            file_meta.append((idx, item, "dir", None, 0))
            continue
        name = _file_name_of(item)
        is_video = bool(VIDEO_EXT_RE.search(name))
        is_sub = bool(SUBTITLE_EXT_RE.search(name))
        # Do not filter out pure subtitle files by audio language unless they explicitly carry a different audio tag
        langs, is_multi = detect_languages(name)
        inherited = False
        if not langs and not is_multi and subdir_langs:
            langs = set(subdir_langs)
            is_multi = subdir_multi
            inherited = True

        ep_key = extract_episode_key(name, subdir_path, taskname) if is_video else None

        if is_known_lang:
            if lang_prefer in langs:
                # Exact single-language match scores higher than multi-audio
                exact_score = 3 if (len(langs) == 1 and not is_multi) else 2
                if inherited:
                    exact_score -= 0.5
                file_meta.append((idx, item, "match", ep_key, exact_score))
                if ep_key is not None:
                    explicit_preferred_episodes.add(ep_key)
            elif is_multi and not langs:
                file_meta.append((idx, item, "match", ep_key, 1.5))
                if ep_key is not None:
                    explicit_preferred_episodes.add(ep_key)
            elif langs:
                # Explicitly tagged with other audio language(s) only
                if is_sub:
                    file_meta.append((idx, item, "fallback", None, 0))
                else:
                    continue
            else:
                file_meta.append((idx, item, "fallback", ep_key, 1))
        else:
            # Custom language keyword mode
            full_ctx = f"{subdir_path}/{name}" if subdir_path else name
            if matches_keywords(full_ctx, lang_prefer):
                file_meta.append((idx, item, "match", ep_key, 3))
                if ep_key is not None:
                    explicit_preferred_episodes.add(ep_key)
            elif langs and not is_sub:
                continue
            else:
                file_meta.append((idx, item, "fallback", ep_key, 1))

    # Drop untagged fallback videos if an explicit preferred-language sibling exists for the same episode
    kept = []
    for entry in file_meta:
        idx, item, status, ep_key, lang_score = entry
        if status == "fallback" and ep_key is not None and ep_key in explicit_preferred_episodes:
            continue
        kept.append(entry)

    # Deduplicate same-episode video variants when multiple match lang_prefer (e.g. single-lang vs dual-lang)
    best_by_episode = {}
    for entry in kept:
        idx, item, status, ep_key, lang_score = entry
        if status == "dir" or ep_key is None:
            continue
        name = _file_name_of(item)
        rank = (lang_score, _resolution_score(name), _ext_score(name), -idx)
        prev = best_by_episode.get(ep_key)
        if prev is None or rank > prev[0]:
            best_by_episode[ep_key] = (rank, idx)

    winning_indices = {val[1] for val in best_by_episode.values()}
    result = []
    for idx, item, status, ep_key, _ in kept:
        if status != "dir" and ep_key is not None and idx not in winning_indices:
            continue
        result.append(item)
    return result


def send_nas_hub_webhook(event, title, content, level="info", extra=None, config_data=None):
    """Best-effort webhook push to nas-hub (/api/notify). Never raises."""
    url = os.environ.get("NAS_HUB_WEBHOOK") or os.environ.get("WEBHOOK_URL") or ""
    if not url and isinstance(config_data, dict):
        push_cfg = config_data.get("push_config") or {}
        url = push_cfg.get("NAS_HUB_WEBHOOK") or push_cfg.get("WEBHOOK_URL") or ""
    url = str(url).strip()
    if not url:
        return False
    payload = {
        "channel": "media",
        "source": "quark-auto-save",
        "event": event,
        "level": level,
        "title": title,
        "content": content,
        "extra": extra or {},
    }
    try:
        resp = requests.post(url, json=payload, timeout=5)
        if resp.status_code >= 400:
            print(f"Webhook 推送返回 HTTP {resp.status_code}: {url}")
            return False
        return True
    except Exception as exc:
        print(f"Webhook 推送失败（已忽略）: {exc}")
        return False
