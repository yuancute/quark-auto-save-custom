import ast
import copy
from datetime import datetime
import os
from pathlib import Path
import re
import sys
import unittest

OVERLAY_DIR = Path(
    os.environ.get(
        "QAS_APP_ROOT",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "overlay")),
    )
)
if str(OVERLAY_DIR) not in sys.path:
    sys.path.insert(0, str(OVERLAY_DIR))

import regex_presets as rules  # noqa: E402
from transfer_preview import simulate_transfer_plan  # noqa: E402

core_path = Path(os.environ.get("QAS_MAIN_PATH", OVERLAY_DIR / "quark_auto_save.py"))
node = next(
    n
    for n in ast.parse(core_path.read_text(encoding="utf-8")).body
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


class TransferPreviewTests(unittest.TestCase):
    def test_multi_season_split_language_with_nas_sync_and_extras_skip(self):
        tree = {
            "": [
                {"fid": "s1", "file_name": "第一季", "dir": True},
                {"fid": "s2", "file_name": "第二季", "dir": True},
                {"fid": "ext", "file_name": "花絮特辑", "dir": True},
            ],
            "s1": [
                {"fid": "s1_cn", "file_name": "国语版", "dir": True},
                {"fid": "s1_hk", "file_name": "粤语版", "dir": True},
            ],
            "s1_cn": [
                {"fid": "f1", "file_name": "甄嬛传.EP01.1080P.mp4", "dir": False, "updated_at": 100},
                {"fid": "f2", "file_name": "甄嬛传.EP02.1080P.mp4", "dir": False, "updated_at": 200},
                {"fid": "f_pv", "file_name": "甄嬛传.预告片.mp4", "dir": False, "updated_at": 250},
            ],
            "s1_hk": [
                {"fid": "f_hk", "file_name": "甄嬛传.EP01.粤语.mp4", "dir": False, "updated_at": 100},
            ],
            "s2": [
                {"fid": "f3", "file_name": "甄嬛传.S02E01.国语.mkv", "dir": False, "updated_at": 300},
            ],
            "ext": [
                {"fid": "f_ext", "file_name": "幕后花絮01.mp4", "dir": False, "updated_at": 400},
            ],
        }
        task = {
            "taskname": "甄嬛传",
            "savepath": "/NAS/电视剧/甄嬛传",
            "pattern": "$TV_AUTO",
            "replace": "",
            "lang_prefer": "mandarin",
            "exclude_extras": True,
            "organize_seasons": True,
            "recursive_rename": True,
            "addition": {
                "alist_sync": {
                    "enable": True,
                    "save_path": "/电视剧/甄嬛传",
                    "full_path_mode": False,
                }
            },
        }
        plan = simulate_transfer_plan(
            fetch_dir_fn=lambda fid: tree.get(fid, []),
            task=task,
            rename_class=MagicRename,
            nas_mount_path="/NAS-Storage",
        )

        transferred = [it for it in plan["items"] if it["status"] == "transfer"]
        self.assertEqual(len(transferred), 3)
        self.assertEqual(
            [it["quark_path"] for it in transferred],
            [
                "/NAS/电视剧/甄嬛传/Season 01/甄嬛传.S01E01.mp4",
                "/NAS/电视剧/甄嬛传/Season 01/甄嬛传.S01E02.mp4",
                "/NAS/电视剧/甄嬛传/Season 02/甄嬛传.S02E01.mkv",
            ],
        )
        self.assertEqual(
            [it["nas_path"] for it in transferred],
            [
                "/NAS-Storage/电视剧/甄嬛传/Season 01/甄嬛传.S01E01.mp4",
                "/NAS-Storage/电视剧/甄嬛传/Season 01/甄嬛传.S01E02.mp4",
                "/NAS-Storage/电视剧/甄嬛传/Season 02/甄嬛传.S02E01.mkv",
            ],
        )

        skipped_dirs = [it for it in plan["items"] if it["type"] == "dir" and it["status"] == "skipped"]
        self.assertEqual(len(skipped_dirs), 2)
        reasons_by_name = {it["file_name"]: it["reason"] for it in skipped_dirs}
        self.assertIn("国语", reasons_by_name["粤语版"])
        self.assertIn("花絮", reasons_by_name["花絮特辑"])

        self.assertEqual(plan["detected_languages"], ["mandarin", "cantonese"])
        self.assertFalse(plan["summary"]["has_conflicts"])
        self.assertTrue(plan["summary"]["alist_enabled"])
        self.assertTrue(plan["summary"]["nas_mount_known"])

    def test_collision_detected_when_multi_language_not_filtered_and_resolved_when_filtered(self):
        tree = {
            "": [
                {"fid": "f1", "file_name": "E01.国语.mkv", "dir": False},
                {"fid": "f2", "file_name": "E01.粤语.mkv", "dir": False},
            ]
        }
        base_task = {
            "taskname": "港剧",
            "savepath": "/NAS/电视剧/港剧",
            "pattern": "$TV_AUTO",
            "replace": "",
            "lang_prefer": "",
            "exclude_extras": True,
            "organize_seasons": True,
            "recursive_rename": True,
        }
        plan_all = simulate_transfer_plan(lambda fid: tree.get(fid, []), base_task, MagicRename)
        self.assertTrue(plan_all["summary"]["has_conflicts"])
        self.assertEqual(plan_all["summary"]["conflict_count"], 2)
        self.assertTrue(all(it["conflict"] for it in plan_all["items"]))

        filtered_task = {**base_task, "lang_prefer": "mandarin"}
        plan_cn = simulate_transfer_plan(lambda fid: tree.get(fid, []), filtered_task, MagicRename)
        self.assertFalse(plan_cn["summary"]["has_conflicts"])
        self.assertEqual(plan_cn["summary"]["transfer_count"], 1)
        self.assertEqual(plan_cn["summary"]["skipped_count"], 1)

    def test_single_root_folder_unwrap_and_alist_modes(self):
        tree = {
            "": [{"fid": "top", "file_name": "庆余年第一季", "dir": True}],
            "top": [
                {"fid": "f1", "file_name": "第01集.mkv", "dir": False},
            ],
        }
        task = {
            "taskname": "庆余年",
            "savepath": "/NAS/电视剧/庆余年",
            "pattern": "$TV_AUTO",
            "replace": "",
            "organize_seasons": True,
            "recursive_rename": True,
            "addition": {
                "alist_sync": {
                    "enable": True,
                    "save_path": "/Media/TV/庆余年",
                    "full_path_mode": True,
                }
            },
        }
        plan = simulate_transfer_plan(lambda fid: tree.get(fid, []), task, MagicRename, nas_mount_path="/IgnoredMount")
        self.assertEqual(plan["summary"]["transfer_count"], 1)
        item = plan["items"][0]
        self.assertEqual(item["source_path"], "庆余年第一季/第01集.mkv")
        self.assertEqual(item["quark_path"], "/NAS/电视剧/庆余年/Season 01/庆余年.S01E01.mkv")
        self.assertEqual(item["nas_path"], "/Media/TV/庆余年/Season 01/庆余年.S01E01.mkv")

        disabled_task = {**task, "addition": {"alist_sync": {"enable": False, "save_path": "/Media/TV/庆余年"}}}
        plan_disabled = simulate_transfer_plan(lambda fid: tree.get(fid, []), disabled_task, MagicRename)
        self.assertFalse(plan_disabled["summary"]["alist_enabled"])
        self.assertIsNone(plan_disabled["items"][0]["nas_path"])

    def test_sequence_placeholder_preserves_index_mapping_after_sort(self):
        tree = {
            "": [
                {"fid": "f2", "file_name": "clip_b.mp4", "dir": False, "updated_at": 200},
                {"fid": "f1", "file_name": "clip_a.mp4", "dir": False, "updated_at": 100},
            ]
        }
        task = {
            "taskname": "合集",
            "savepath": "/NAS/综艺/合集",
            "pattern": r"^.*?\.(mp4)$",
            "replace": r"{TASKNAME}.E{II}.\1",
            "organize_seasons": False,
        }
        plan = simulate_transfer_plan(lambda fid: tree.get(fid, []), task, MagicRename)
        by_src = {it["file_name"]: it["final_name"] for it in plan["items"]}
        self.assertEqual(by_src["clip_a.mp4"], "合集.E01.mp4")
        self.assertEqual(by_src["clip_b.mp4"], "合集.E02.mp4")

    def test_selected_fids_restricts_root_files(self):
        tree = {
            "": [
                {"fid": "f1", "file_name": "S01E01.mkv", "dir": False},
                {"fid": "f2", "file_name": "S01E02.mkv", "dir": False},
            ]
        }
        task = {
            "taskname": "测试剧",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_AUTO",
            "replace": "",
            "selected_fids": ["f2"],
        }
        plan = simulate_transfer_plan(lambda fid: tree.get(fid, []), task, MagicRename)
        self.assertEqual(plan["summary"]["transfer_count"], 1)
        self.assertEqual(plan["items"][0]["file_name"], "S01E02.mkv")

    def test_peppa_pig_mixed_season_folders_and_cjk_attached_episodes(self):
        tree = {
            "": [
                {"fid": "s6", "file_name": "小猪佩奇6", "dir": True},
                {"fid": "en", "file_name": "小猪佩奇 英语版 1-7季（中英双语字幕版）", "dir": True},
                {"fid": "s8", "file_name": "小猪佩奇8", "dir": True},
            ],
            "s6": [
                {"fid": "f6_7", "file_name": "小猪佩奇第六季.Peppa.Pig.Season.6.E07.4K.WEB-DL.H265.AAC-OurTV.mp4", "dir": False},
            ],
            "en": [
                {"fid": "f_en", "file_name": "Peppa.Pig.S01E01.mp4", "dir": False},
            ],
            "s8": [
                {"fid": "f8_12", "file_name": "小猪佩奇第八季中文12.mp4", "dir": False},
                {"fid": "f8_17", "file_name": "小猪佩奇第八季中文17.mp4", "dir": False},
                {"fid": "f8_01", "file_name": "01.mp4", "dir": False},
            ],
        }
        task = {
            "taskname": "小猪佩奇",
            "savepath": "/NAS/儿童/小猪佩奇",
            "pattern": "$TV_AUTO",
            "replace": "",
            "lang_prefer": "mandarin",
            "exclude_extras": True,
            "organize_seasons": True,
            "recursive_rename": True,
            "addition": {
                "alist_sync": {"enable": True, "save_path": "/儿童/小猪佩奇", "full_path_mode": False}
            },
        }
        plan = simulate_transfer_plan(lambda fid: tree.get(fid, []), task, MagicRename, nas_mount_path="/本地视频")
        transferred = [it for it in plan["items"] if it["status"] == "transfer"]
        self.assertEqual(
            [it["quark_path"] for it in transferred],
            [
                "/NAS/儿童/小猪佩奇/Season 06/小猪佩奇.S06E07.mp4",
                "/NAS/儿童/小猪佩奇/Season 08/小猪佩奇.S08E12.mp4",
                "/NAS/儿童/小猪佩奇/Season 08/小猪佩奇.S08E17.mp4",
                "/NAS/儿童/小猪佩奇/Season 08/小猪佩奇.S08E01.mp4",
            ],
        )
        self.assertEqual(
            [it["nas_path"] for it in transferred],
            [
                "/本地视频/儿童/小猪佩奇/Season 06/小猪佩奇.S06E07.mp4",
                "/本地视频/儿童/小猪佩奇/Season 08/小猪佩奇.S08E12.mp4",
                "/本地视频/儿童/小猪佩奇/Season 08/小猪佩奇.S08E17.mp4",
                "/本地视频/儿童/小猪佩奇/Season 08/小猪佩奇.S08E01.mp4",
            ],
        )
        skipped_dirs = [it for it in plan["items"] if it["type"] == "dir" and it["status"] == "skipped"]
        self.assertEqual(len(skipped_dirs), 1)
        self.assertEqual(skipped_dirs[0]["file_name"], "小猪佩奇 英语版 1-7季（中英双语字幕版）")
        self.assertEqual(plan["detected_languages"], ["mandarin", "english"])
        self.assertFalse(plan["summary"]["has_conflicts"])


if __name__ == "__main__":
    unittest.main()
