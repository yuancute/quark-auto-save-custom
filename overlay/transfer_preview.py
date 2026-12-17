"""Read-only dry-run transfer & NAS sync path preview engine."""

import re

from media_filters import (
    LANG_PRESETS,
    detect_languages,
    extract_season_from_path,
    filter_task_files,
    has_smart_rules,
    is_extra_or_junk,
    matches_keywords,
    normalize_lang_prefer,
    parse_keywords,
    should_enter_subdir,
)
from regex_presets import recommend_rule

_LANG_LABELS = {p["key"]: p["label"] for p in LANG_PRESETS}


def _norm_path(path):
    cleaned = re.sub(r"/{2,}", "/", "/" + str(path or "").lstrip("/"))
    return cleaned.rstrip("/") or "/"


def _join_path(*parts):
    joined = "/".join(str(p).strip("/") for p in parts if str(p or "").strip("/"))
    return "/" + joined if joined else "/"


def _explain_dir_skip(dir_name, task, context_subdir=""):
    dir_exclude = parse_keywords(task.get("dir_exclude"))
    if dir_exclude and matches_keywords(dir_name, dir_exclude):
        return "命中排除子目录"
    if task.get("exclude_extras") and is_extra_or_junk(dir_name):
        return "花絮 / 广告目录"
    lang_prefer = normalize_lang_prefer(task.get("lang_prefer"))
    if lang_prefer:
        langs, is_multi = detect_languages(dir_name)
        if langs and lang_prefer not in langs and not is_multi:
            return f"非所选语言（{_LANG_LABELS.get(lang_prefer, lang_prefer)}）"
    return "按智能规则跳过子目录"


def _explain_file_skip(name, task, context_subdir=""):
    if task.get("exclude_extras") and is_extra_or_junk(name):
        return "花絮 / 广告"
    include_kw = parse_keywords(task.get("include_keywords"))
    if include_kw and not matches_keywords(name, include_kw):
        return "不含包含关键词"
    exclude_kw = parse_keywords(task.get("exclude_keywords"))
    if exclude_kw and matches_keywords(name, exclude_kw):
        return "命中排除关键词"
    lang_prefer = normalize_lang_prefer(task.get("lang_prefer"))
    if lang_prefer:
        langs, is_multi = detect_languages(name)
        if not langs and context_subdir:
            langs, is_multi = detect_languages(context_subdir)
        if langs and lang_prefer not in langs and not is_multi:
            return f"非所选语言（{_LANG_LABELS.get(lang_prefer, lang_prefer)}）"
    return "按智能规则过滤"


def _compute_nas_base(task, nas_mount_path=""):
    alist = ((task.get("addition") or {}).get("alist_sync") or {})
    if not alist.get("enable"):
        return False, "", False
    mount = str(nas_mount_path or "").rstrip("/")
    mount_known = bool(mount)
    alist_save_path = str(alist.get("save_path") or "").strip()
    full_path_mode = bool(alist.get("full_path_mode"))
    quark_savepath = str(task.get("savepath") or "").strip()

    if not alist_save_path:
        base = _join_path(mount, quark_savepath) if mount_known else _norm_path(quark_savepath)
    elif full_path_mode:
        base = _norm_path(alist_save_path)
    else:
        base = _join_path(mount, alist_save_path) if mount_known else _norm_path(alist_save_path)
    return True, base, mount_known


def _filter_candidates_root(files, task):
    selected_raw = task.get("selected_fids") or []
    selected_fids = {str(fid) for fid in selected_raw if isinstance(fid, str) and fid}
    start_from = task.get("start_from") or ""
    if selected_fids:
        files = [f for f in files if not f.get("dir") and str(f.get("fid", "")) in selected_fids]
    if start_from:
        names = [f.get("file_name", "") for f in files]
        if start_from in names:
            idx = names.index(start_from)
            files = files[idx:]
    return files


def simulate_transfer_plan(
    fetch_dir_fn,
    task,
    rename_class,
    magic_regex=None,
    root_pdir_fid="",
    nas_mount_path="",
    max_depth=4,
    max_dirs=30,
    max_items=300,
):
    """Simulate Quark transfer + rename + season archive + Alist NAS sync without writing anything."""
    task = task if isinstance(task, dict) else {}
    taskname = str(task.get("taskname") or "").strip() or "任务名"
    base_savepath = _norm_path(task.get("savepath") or f"/NAS/{taskname}")
    smart_mode = has_smart_rules(task)
    organize_seasons = bool(task.get("organize_seasons"))
    recursive_rename = bool(task.get("recursive_rename"))
    alist_enabled, nas_base, nas_mount_known = _compute_nas_base(task, nas_mount_path)

    mr = rename_class(magic_regex or {})
    mr.set_taskname(taskname)
    raw_pattern = str(task.get("pattern") or "")
    raw_replace = str(task.get("replace") or "")
    pattern, replace = mr.magic_regex_conv(raw_pattern, raw_replace)
    compiled = re.compile(pattern) if pattern else None

    items = []
    discovered_languages = set()
    discovered_video_names = []
    visited_dirs = 0
    truncated = False

    def collect_langs(name):
        langs, _ = detect_languages(name)
        discovered_languages.update(langs)

    def record_item(entry):
        nonlocal truncated
        if len(items) >= max_items:
            truncated = True
            return False
        items.append(entry)
        return True

    def walk(pdir_fid, subdir_path="", depth=0):
        nonlocal visited_dirs, truncated
        if depth > max_depth or visited_dirs >= max_dirs:
            truncated = True
            return
        visited_dirs += 1

        raw_list = fetch_dir_fn(pdir_fid) or []
        unwrapped_dir = ""
        if depth == 0 and not pdir_fid and len(raw_list) == 1 and raw_list[0].get("dir"):
            unwrapped_dir = raw_list[0].get("file_name", "")
            collect_langs(unwrapped_dir)
            raw_list = fetch_dir_fn(raw_list[0]["fid"]) or []

        for entry in raw_list:
            collect_langs(entry.get("file_name", ""))

        candidates = _filter_candidates_root(raw_list, task) if depth == 0 else list(raw_list)
        context_subdir = subdir_path or (f"/{unwrapped_dir}" if unwrapped_dir else "")
        allowed_file_names = None
        if smart_mode:
            only_files = [f for f in candidates if not f.get("dir")]
            kept_files = filter_task_files(only_files, task, subdir_path=context_subdir)
            allowed_file_names = {f.get("file_name", "") for f in kept_files}

        mr_dir = rename_class(magic_regex or {})
        mr_dir.set_taskname(taskname)
        if hasattr(mr_dir, "set_subdir"):
            mr_dir.set_subdir(context_subdir)
        should_rename = (not subdir_path) or recursive_rename or smart_mode
        current_savepath = _join_path(base_savepath, subdir_path) if subdir_path else base_savepath

        for entry in candidates:
            name = entry.get("file_name", "")
            source_path = f"{subdir_path.lstrip('/')}/{name}" if subdir_path else name
            if unwrapped_dir and not subdir_path:
                source_path = f"{unwrapped_dir}/{name}"

            if entry.get("dir"):
                if smart_mode and not task.get("update_subdir_resave_mode", False):
                    if not should_enter_subdir(name, task, context_subdir):
                        record_item({
                            "type": "dir",
                            "file_name": name,
                            "source_path": source_path,
                            "final_name": None,
                            "quark_dir": None,
                            "quark_path": None,
                            "nas_dir": None,
                            "nas_path": None,
                            "status": "skipped",
                            "reason": _explain_dir_skip(name, task, context_subdir),
                            "conflict": False,
                        })
                        continue
                    walk(entry.get("fid", ""), f"{subdir_path}/{name}", depth + 1)
                    continue

                search_pattern = task.get("update_subdir") or pattern
                if search_pattern and re.search(search_pattern, name):
                    walk(entry.get("fid", ""), f"{subdir_path}/{name}", depth + 1)
                else:
                    record_item({
                        "type": "dir",
                        "file_name": name,
                        "source_path": source_path,
                        "final_name": None,
                        "quark_dir": None,
                        "quark_path": None,
                        "nas_dir": None,
                        "nas_path": None,
                        "status": "skipped",
                        "reason": "未开启递归或子目录不匹配",
                        "conflict": False,
                    })
                continue

            # Regular file
            discovered_video_names.append(name)
            if allowed_file_names is not None and name not in allowed_file_names:
                record_item({
                    "type": "file",
                    "file_name": name,
                    "source_path": source_path,
                    "final_name": None,
                    "quark_dir": None,
                    "quark_path": None,
                    "nas_dir": None,
                    "nas_path": None,
                    "status": "skipped",
                    "reason": _explain_file_skip(name, task, context_subdir),
                    "conflict": False,
                })
                continue

            if compiled is not None and not compiled.search(name):
                record_item({
                    "type": "file",
                    "file_name": name,
                    "source_path": source_path,
                    "final_name": None,
                    "quark_dir": None,
                    "quark_path": None,
                    "nas_dir": None,
                    "nas_path": None,
                    "status": "skipped",
                    "reason": "不匹配当前命名规则",
                    "conflict": False,
                })
                continue

            if organize_seasons:
                season_num = extract_season_from_path(
                    subdir_path=context_subdir,
                    filename=name,
                    taskname=taskname,
                )
                season_dir = f"Season {(season_num if season_num is not None else 1):02d}"
                target_dir = _join_path(base_savepath, season_dir)
            else:
                target_dir = current_savepath

            final_name = mr_dir.sub(pattern, replace, name) if (should_rename and replace) else name
            quark_path = _join_path(target_dir, final_name)

            nas_dir = None
            nas_path = None
            if alist_enabled:
                rel_dir = target_dir[len(base_savepath):].lstrip("/") if target_dir.startswith(base_savepath) else ""
                nas_dir = _join_path(nas_base, rel_dir) if rel_dir else nas_base
                nas_path = _join_path(nas_dir, final_name)

            record_item({
                "type": "file",
                "file_name": name,
                "source_path": source_path,
                "final_name": final_name,
                "quark_dir": target_dir,
                "quark_path": quark_path,
                "nas_dir": nas_dir,
                "nas_path": nas_path,
                "updated_at": entry.get("updated_at", 0),
                "status": "transfer",
                "reason": "",
                "conflict": False,
            })

    walk(root_pdir_fid, "", 0)

    # Resolve {I}/{II}/{III} sequence numbers grouped by quark_dir
    if re.search(r"\{I+\}", replace):
        by_dir = {}
        for item in items:
            if item["status"] == "transfer":
                by_dir.setdefault(item["quark_dir"], []).append(item)
        for qdir, group in by_dir.items():
            sortable = [
                {
                    "_idx": idx,
                    "file_name": it["file_name"],
                    "file_name_re": it["final_name"],
                    "dir": False,
                    "updated_at": it.get("updated_at", 0),
                }
                for idx, it in enumerate(group)
            ]
            mr.sort_file_list(sortable)
            for resolved in sortable:
                it = group[resolved["_idx"]]
                it["final_name"] = resolved["file_name_re"]
                it["quark_path"] = _join_path(qdir, it["final_name"])
                if it["nas_dir"]:
                    it["nas_path"] = _join_path(it["nas_dir"], it["final_name"])

    # Detect quark_path collisions among planned transfer files
    path_counts = {}
    for item in items:
        if item["status"] == "transfer":
            path_counts[item["quark_path"]] = path_counts.get(item["quark_path"], 0) + 1
    conflict_count = 0
    for item in items:
        item.pop("updated_at", None)
        if item["status"] == "transfer" and path_counts.get(item["quark_path"], 0) > 1:
            item["conflict"] = True
            item["reason"] = "目标文件名冲突（请切换「保留原名」或调整规则/语言）"
            conflict_count += 1

    transfer_items = [it for it in items if it["status"] == "transfer"]
    skipped_files = [it for it in items if it["status"] == "skipped" and it["type"] == "file"]
    skipped_dirs = [it for it in items if it["status"] == "skipped" and it["type"] == "dir"]
    quark_dirs = sorted({it["quark_dir"] for it in transfer_items if it["quark_dir"]})
    nas_dirs = sorted({it["nas_dir"] for it in transfer_items if it["nas_dir"]})
    ordered_langs = [p["key"] for p in LANG_PRESETS if p["key"] in discovered_languages]

    hint_match = re.search(r"/(电影|电视剧|动漫|儿童|综艺)(?:/|$)", base_savepath)
    hint = hint_match.group(1) if hint_match else ""
    advice = None
    if discovered_video_names:
        try:
            advice = recommend_rule(
                discovered_video_names[:200],
                taskname,
                magic_regex or {},
                rename_class,
                hint=hint,
                task=task,
            )
        except Exception:
            advice = None

    return {
        "items": items,
        "detected_languages": ordered_langs,
        "recommended_rule": (
            {"key": advice["key"], "label": advice["label"], "reason": advice.get("reason", "")}
            if advice and advice.get("key")
            else None
        ),
        "summary": {
            "total_files": len(transfer_items) + len(skipped_files),
            "transfer_count": len(transfer_items),
            "skipped_count": len(skipped_files),
            "dir_skipped_count": len(skipped_dirs),
            "conflict_count": conflict_count,
            "has_conflicts": conflict_count > 0,
            "quark_base": base_savepath,
            "quark_dirs": quark_dirs,
            "alist_enabled": alist_enabled,
            "nas_base": nas_base,
            "nas_mount_known": nas_mount_known,
            "nas_dirs": nas_dirs,
            "truncated": truncated,
        },
    }
