"""Unit tests for dynamic media filters, multi-season helpers, enhanced alist_sync, and nas-hub webhooks."""

import ast
import contextlib
import copy
from datetime import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

OVERLAY_DIR = Path(__file__).resolve().parent.parent / "overlay"
sys.path.insert(0, str(OVERLAY_DIR))

import media_filters as mf
import regex_presets as rules

# Extract MagicRename cleanly (same isolation approach as test_regex_presets.py)
core_path = Path(os.environ.get("QAS_MAIN_PATH", OVERLAY_DIR / "quark_auto_save.py"))
node = next(
    n
    for n in ast.parse(core_path.read_text()).body
    if isinstance(n, ast.ClassDef) and n.name == "MagicRename"
)
namespace = {
    "copy": copy,
    "re": re,
    "datetime": datetime,
    "PRESET_RULES": rules.PRESET_RULES,
    "EXTRA_VARIABLE_KEYS": rules.EXTRA_VARIABLE_KEYS,
    "format_regex_variables": rules.format_regex_variables,
    "natsorted": sorted,
}
exec(compile(ast.Module(body=[node], type_ignores=[]), str(core_path), "exec"), namespace)
MagicRename = namespace["MagicRename"]

# Load alist_sync plugin
plugin_path = Path(os.environ.get("ALIST_PLUGIN_PATH", OVERLAY_DIR / "plugins" / "alist_sync.py"))
spec = importlib.util.spec_from_file_location("alist_sync_enhanced_under_test", plugin_path)
alist_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alist_module)
AlistSync = alist_module.Alist_sync


class MockResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status_code = status

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code != 200:
            raise alist_module.requests.exceptions.HTTPError("mock error")


def ok_list(content):
    return MockResponse({"code": 200, "message": "success", "data": {"content": content}})


class MediaFilterTests(unittest.TestCase):
    def test_subtitle_tags_are_not_misclassified_as_audio_language(self):
        langs, is_multi = mf.detect_languages("日剧.S01E01.中文字幕.1080p.mkv")
        self.assertEqual(langs, set())
        self.assertFalse(is_multi)

        langs2, is_multi2 = mf.detect_languages("Show.S01E01.中日双语字幕.mkv")
        self.assertEqual(langs2, set())
        self.assertFalse(is_multi2)

        langs3, is_multi3 = mf.detect_languages("港剧.S01E01.粤语.中文字幕.mkv")
        self.assertEqual(langs3, {"cantonese"})
        self.assertFalse(is_multi3)

    def test_compound_dual_audio_detection(self):
        langs, _ = mf.detect_languages("使徒行者.S01E01.国粤双语.1080p.mkv")
        self.assertEqual(langs, {"mandarin", "cantonese"})

        langs2, _ = mf.detect_languages("柯南.E01.国日双语.mp4")
        self.assertEqual(langs2, {"mandarin", "japanese"})

    def test_same_folder_multi_language_prefers_target_and_deduplicates_siblings(self):
        files = [
            "剧名.E01.国语.1080p.mkv",
            "剧名.E01.粤语.1080p.mkv",
            "剧名.E02.国语.1080p.mkv",
            "剧名.E02.粤语.1080p.mkv",
            "剧名.E03.国粤双语.1080p.mkv",
        ]
        mandarin_only = mf.filter_task_files(files, {"lang_prefer": "mandarin", "taskname": "剧名"})
        self.assertEqual(
            mandarin_only,
            ["剧名.E01.国语.1080p.mkv", "剧名.E02.国语.1080p.mkv", "剧名.E03.国粤双语.1080p.mkv"],
        )

        cantonese_only = mf.filter_task_files(files, {"lang_prefer": "cantonese", "taskname": "剧名"})
        self.assertEqual(
            cantonese_only,
            ["剧名.E01.粤语.1080p.mkv", "剧名.E02.粤语.1080p.mkv", "剧名.E03.国粤双语.1080p.mkv"],
        )

    def test_single_language_beats_dual_audio_and_untagged_sibling(self):
        files = [
            "01.mkv",
            "01.国粤双语.mkv",
            "01.粤语.mkv",
            "02.mkv",
        ]
        result = mf.filter_task_files(files, {"lang_prefer": "cantonese", "taskname": "示例"})
        self.assertEqual(result, ["01.粤语.mkv", "02.mkv"])

    def test_subtitle_files_are_preserved_with_language_filter(self):
        files = [
            "Show.S01E01.国语.mkv",
            "Show.S01E01.粤语.mkv",
            "Show.S01E01.zh-CN.srt",
        ]
        result = mf.filter_task_files(files, {"lang_prefer": "mandarin", "taskname": "Show"})
        self.assertEqual(result, ["Show.S01E01.国语.mkv", "Show.S01E01.zh-CN.srt"])

    def test_extras_and_junk_exclusion(self):
        files = [
            "Show.S01E01.mkv",
            "Show.S01E01.预告.mp4",
            "Show.幕后花絮.mp4",
            "Show.NCOP.mkv",
            "Show.OP.mkv",
            "Open.World.S01E02.mkv",
            "Episode.03.mkv",
            "关注公众号防失联.jpg",
        ]
        result = mf.filter_task_files(files, {"exclude_extras": True, "taskname": "Show"})
        self.assertEqual(result, ["Show.S01E01.mkv", "Open.World.S01E02.mkv", "Episode.03.mkv"])

    def test_subdir_filtering_by_language_extras_and_dir_exclude(self):
        task = {
            "lang_prefer": "mandarin",
            "exclude_extras": True,
            "dir_exclude": "合集|4K原盘",
        }
        self.assertTrue(mf.should_enter_subdir("第一季", task))
        self.assertTrue(mf.should_enter_subdir("国语版", task))
        self.assertTrue(mf.should_enter_subdir("国粤双语版", task))
        self.assertFalse(mf.should_enter_subdir("粤语版", task))
        self.assertFalse(mf.should_enter_subdir("花絮特辑", task))
        self.assertFalse(mf.should_enter_subdir("Extras", task))
        self.assertFalse(mf.should_enter_subdir("全集4K原盘", task))

    def test_season_extraction_from_subdir_and_filename_priority(self):
        self.assertEqual(mf.extract_season_from_path("/第二季/国语版", "01.mp4", "示例"), 2)
        self.assertEqual(mf.extract_season_from_path("/Season 3", "E05.mkv", "示例"), 3)
        self.assertEqual(mf.extract_season_from_path("/第一季", "Show.S02E01.mkv", "示例"), 2)
        self.assertEqual(mf.extract_season_from_path("", "01.mp4", "庆余年 第二季"), 2)
        # Default-S01 filename typo inside explicit Season>=2 folder should trust subdir season
        self.assertEqual(mf.extract_season_from_path("/S2", "S01E20 4K.mp4", "剑来"), 2)
        self.assertEqual(mf.extract_season_from_path("/第三季", "S01E05.mkv", "示例"), 3)
        # Season ranges and episode-count folder names must NOT be misclassified as a season number
        self.assertIsNone(mf.extract_season_from_path("/剑来 S01-S02", "01.mp4", "剑来"))
        self.assertIsNone(mf.extract_season_from_path("/Season 1-2", "01.mp4", "示例"))
        self.assertIsNone(mf.extract_season_from_path("/剑来 更新至18", "01.mp4", "剑来"))
        self.assertIsNone(mf.extract_season_from_path("/云初令 全24", "01.mp4", "云初令"))
        self.assertIsNone(mf.extract_season_from_path("/剑来(1)", "01.mp4", "剑来"))

    def test_regex_recommend_and_preview_respect_lang_filter_and_subdir_season(self):
        files = ["01.国语.mkv", "01.粤语.mkv", "02.国语.mkv", "02.粤语.mkv", "预告.mp4"]
        task = {"lang_prefer": "mandarin", "exclude_extras": True}
        rec = rules.recommend_rule(
            files, "港剧", {}, MagicRename, hint="电视剧", subdir_path="/第二季", task=task
        )
        self.assertEqual(rec["key"], "$TV_AUTO")
        self.assertEqual(
            [p["file_name_re"] for p in rec["preview"]],
            ["港剧.S02E01.mkv", "港剧.S02E02.mkv"],
        )

        prev = rules.preview_rule(
            files,
            "港剧",
            rules.PRESET_RULES["$TV_NUMBER"],
            MagicRename,
            subdir_path="/第二季",
            task=task,
        )
        self.assertFalse(prev["collision"])
        self.assertEqual(prev["matched_count"], 2)
        by_name = {p["file_name"]: p for p in prev["preview"]}
        self.assertEqual(by_name["01.国语.mkv"]["file_name_re"], "港剧.S02E01.mkv")
        self.assertFalse(by_name["01.粤语.mkv"]["matched"])
        self.assertTrue(by_name["01.粤语.mkv"].get("filtered"))

    def test_validate_task_filters(self):
        mf.validate_task_filters({"lang_prefer": "mandarin", "exclude_extras": True, "organize_seasons": False})
        with self.assertRaises(ValueError):
            mf.validate_task_filters({"exclude_extras": "yes"})
        with self.assertRaises(ValueError):
            mf.validate_task_filters({"lang_prefer": 123})
        with self.assertRaises(ValueError):
            mf.validate_task_filters({"dir_exclude": ["a"]})

    def test_chinese_audio_vs_subtitle_and_folder_trailing_season(self):
        self.assertEqual(mf.detect_languages("小猪佩奇第八季中文12.mp4")[0], {"mandarin"})
        self.assertEqual(mf.detect_languages("小猪佩奇 英语版 1-7季（中英双语字幕版）")[0], {"english"})
        self.assertEqual(mf.detect_languages("日剧.S01E01.中文字幕.mkv")[0], set())
        self.assertEqual(mf.detect_languages("电影.简体中文.srt")[0], set())

        self.assertEqual(mf.extract_season_from_path("/小猪佩奇6", "01.mp4", "小猪佩奇"), 6)
        self.assertEqual(mf.extract_season_from_path("/小猪佩奇8", "01.mp4", "小猪佩奇"), 8)
        self.assertIsNone(mf.extract_season_from_path("/小猪佩奇 英语版 1-7季", "01.mp4", "小猪佩奇"))
        self.assertIsNone(mf.extract_season_from_path("/流浪地球2", "movie.mkv", "流浪地球2"))

    def test_webhook_dispatch_and_graceful_failure(self):
        with patch.dict(os.environ, {"NAS_HUB_WEBHOOK": "http://nas-hub:8000/api/notify"}, clear=False):
            with patch.object(mf.requests, "post", return_value=MockResponse({}, status=200)) as mock_post:
                ok = mf.send_nas_hub_webhook("media.saved", "新增追更", "S01E01.mkv", extra={"count": 1})
                self.assertTrue(ok)
                self.assertEqual(mock_post.call_args.args[0], "http://nas-hub:8000/api/notify")
                payload = mock_post.call_args.kwargs["json"]
                self.assertEqual(payload["channel"], "media")
                self.assertEqual(payload["event"], "media.saved")
                self.assertEqual(payload["extra"]["count"], 1)

            with patch.object(mf.requests, "post", side_effect=RuntimeError("conn refused")):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertFalse(mf.send_nas_hub_webhook("media.saved", "t", "c"))


class AlistSyncEnhancedTests(unittest.TestCase):
    def test_trailing_slash_in_url_is_normalized(self):
        with patch.object(
            alist_module.requests,
            "request",
            return_value=MockResponse({"code": 200, "data": {"username": "admin"}}),
        ) as req:
            with contextlib.redirect_stdout(io.StringIO()):
                plugin = AlistSync(
                    url="http://openlist:5244///",
                    token="tok",
                    quark_storage_id=1,
                    save_storage_id=2,
                    tv_mode="",
                )
            self.assertTrue(plugin.is_active)
            self.assertEqual(plugin.url, "http://openlist:5244")
            self.assertEqual(req.call_args.args[1], "http://openlist:5244/api/me")

    def test_recursive_season_subdir_sync_creates_dirs_and_copies_missing(self):
        plugin = object.__new__(AlistSync)
        plugin.url = "http://mock.invalid/"
        plugin.token = "tok"
        plugin.quark_storage_id = 1
        plugin.save_storage_id = 2
        plugin.tv_mode = 0
        plugin.get_storage_path = lambda sid: (
            {"driver": "Quark", "mount_path": "/quark", "addition": '{"root_folder_id":"0"}'}
            if sid == 1
            else {"driver": "Local", "mount_path": "/local"}
        )

        fs = {
            "/quark/NAS/剧名": [
                {"name": "Season 01", "is_dir": True},
                {"name": "Season 02", "is_dir": True},
            ],
            "/quark/NAS/剧名/Season 01": [
                {"name": "剧名.S01E01.mkv", "is_dir": False},
                {"name": "剧名.S01E02.mkv", "is_dir": False},
            ],
            "/quark/NAS/剧名/Season 02": [
                {"name": "剧名.S02E01.mkv", "is_dir": False},
            ],
            "/local/电视剧/剧名": [
                {"name": "Season 01", "is_dir": True},
            ],
            "/local/电视剧/剧名/Season 01": [
                {"name": "剧名.S01E01.mkv", "is_dir": False},
            ],
        }
        mkdirs = []
        copies = []

        def fake_send(method, url, **kwargs):
            payload = json.loads(kwargs["data"])
            if url.endswith("/api/fs/mkdir"):
                mkdirs.append(payload["path"])
                fs.setdefault(payload["path"], [])
                return MockResponse({"code": 200, "message": "success", "data": None})
            if url.endswith("/api/fs/copy"):
                copies.append((payload["src_dir"], payload["dst_dir"], list(payload["names"])))
                return MockResponse({"code": 200, "message": "success", "data": None})
            if url.endswith("/api/fs/list"):
                path = payload["path"]
                if path not in fs:
                    return MockResponse({"code": 500, "message": "object not found", "data": None})
                return ok_list(fs[path])
            raise AssertionError(f"Unexpected URL {url}")

        plugin._send_request = fake_send
        task = {
            "taskname": "剧名",
            "savepath": "/NAS/剧名",
            "addition": {
                "alist_sync": {
                    "enable": True,
                    "save_path": "/电视剧/剧名",
                    "verify_path": "",
                    "full_path_mode": False,
                }
            },
        }
        with contextlib.redirect_stdout(io.StringIO()):
            plugin.run(task)

        self.assertEqual(mkdirs, ["/local/电视剧/剧名/Season 02"])
        self.assertEqual(
            copies,
            [
                ("/quark/NAS/剧名/Season 01", "/local/电视剧/剧名/Season 01", ["剧名.S01E02.mkv"]),
                ("/quark/NAS/剧名/Season 02", "/local/电视剧/剧名/Season 02", ["剧名.S02E01.mkv"]),
            ],
        )
        self.assertEqual(plugin.synced_files, ["Season 01/剧名.S01E02.mkv", "Season 02/剧名.S02E01.mkv"])

    def test_tv_mode_escapes_special_chars_and_handles_mkv_preference_and_subtitles(self):
        plugin = object.__new__(AlistSync)
        plugin.tv_mode = True
        plugin.taskname = "Re:从零开始(2024)"
        source = [
            {"name": "Re:从零开始(2024).S01E01.mp4", "is_dir": False},
            {"name": "Re:从零开始(2024).S01E01.mkv", "is_dir": False},
            {"name": "Re:从零开始(2024).S01E01.zh-CN.ass", "is_dir": False},
            {"name": "Re:从零开始(2024).S01E02.ts", "is_dir": False},
            {"name": "杂项说明.txt", "is_dir": False},
        ]
        target = [
            {"name": "Re:从零开始(2024).S01E02.mp4", "is_dir": False},
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            plugin.get_save_file(target, source)
        self.assertEqual(
            plugin.save_file_data,
            ["Re:从零开始(2024).S01E01.mkv", "Re:从零开始(2024).S01E01.zh-CN.ass"],
        )

    def test_detect_available_languages_ignores_subtitle_tags(self):
        items = [
            {"file_name": "国语配音", "dir": True},
            {"file_name": "剧名.S01E01.日语.中文字幕.mkv", "dir": False},
            {"file_name": "剧名.S01E01.粤语版.mkv", "dir": False},
            {"file_name": "剧名.S01E01.中英双语字幕.mkv", "dir": False},
        ]
        self.assertEqual(mf.detect_available_languages(items), ["mandarin", "cantonese", "japanese"])


if __name__ == "__main__":
    unittest.main()
