import ast
import copy
from datetime import datetime
import os
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "overlay"))
import regex_presets as rules

core_path = Path(os.environ.get("QAS_MAIN_PATH", Path(__file__).resolve().parent.parent / "overlay" / "quark_auto_save.py"))
node = next(n for n in ast.parse(core_path.read_text()).body if isinstance(n, ast.ClassDef) and n.name == "MagicRename")
namespace = {"copy": copy, "re": re, "datetime": datetime, "PRESET_RULES": rules.PRESET_RULES,
             "EXTRA_VARIABLE_KEYS": rules.EXTRA_VARIABLE_KEYS, "format_regex_variables": rules.format_regex_variables,
             "natsorted": sorted}
exec(compile(ast.Module(body=[node], type_ignores=[]), str(core_path), "exec"), namespace)
MagicRename = namespace["MagicRename"]


class RegexPresetTests(unittest.TestCase):
    def recommend(self, files, hint="", configured=None):
        return rules.recommend_rule(files, "示例", configured or {}, MagicRename, hint)

    def test_all_presets_compile(self):
        self.assertEqual(len(rules.PRESETS), 5)
        self.assertEqual(
            [p["key"] for p in rules.PRESETS],
            ["$TV_AUTO", "$VARIETY_AUTO", "$MOVIE_AUTO", "$MEDIA_KEEP", "$VIDEO_FILES"],
        )
        for preset in (*rules.PRESETS, *rules.LEGACY_PRESETS):
            with self.subTest(key=preset["key"]):
                re.compile(preset["pattern"])

    def test_episode_formats_all_use_tv_auto(self):
        cases = [("E29.mkv", "示例.S01E29.mkv"),
                 ("剧名.S02E03.1080p.mkv", "示例.S02E03.mkv"),
                 ("ShowS2E3.MP4", "示例.S02E03.MP4"),
                 ("Peppa.Season.10.E04.mp4", "示例.S10E04.mp4"),
                 ("Season 2 Episode 3.mkv", "示例.S02E03.mkv"),
                 ("第二季第十二集.mp4", "示例.S02E12.mp4"),
                 ("第4话.mp4", "示例.S01E04.mp4"),
                 ("01.avi", "示例.S01E01.avi")]
        for name, renamed in cases:
            with self.subTest(name=name):
                result = self.recommend([name])
                self.assertEqual(result["key"], "$TV_AUTO")
                self.assertEqual(result["preview"][0]["file_name_re"], renamed)

    def test_mixed_episode_formats_in_same_folder_handled_by_tv_auto(self):
        names = ["剧名.S01E01.mp4", "第2集.mp4", "EP03.mkv", "04.mp4"]
        result = self.recommend(names)
        self.assertEqual(result["key"], "$TV_AUTO")
        self.assertEqual(
            [p["file_name_re"] for p in result["preview"]],
            ["示例.S01E01.mp4", "示例.S01E02.mp4", "示例.S01E03.mkv", "示例.S01E04.mp4"],
        )

    def test_fansub_numbering(self):
        names = ["[字幕组]剧名 - 03 [1080p].mkv", "[字幕组]剧名 - 04 [1080p].mkv"]
        result = self.recommend(names, "动漫")
        self.assertEqual(result["key"], "$TV_AUTO")
        self.assertEqual([p["file_name_re"] for p in result["preview"]], ["示例.S01E03.mkv", "示例.S01E04.mkv"])

    def test_variety_periods_and_parts(self):
        result = self.recommend(["节目.第十二期（上）.mp4", "节目.第十二期（下）.mp4"])
        self.assertEqual(result["key"], "$VARIETY_AUTO")
        self.assertEqual([p["file_name_re"] for p in result["preview"]], ["示例.第12期上.mp4", "示例.第12期下.mp4"])

    def test_date_formatting(self):
        for name, expected in [("节目.2026-11-4（下）.mp4", "示例.20261104下.mp4"),
                               ("节目.20240229.mp4", "示例.20240229.mp4")]:
            with self.subTest(name=name):
                result = self.recommend([name], "综艺")
                self.assertEqual(result["key"], "$VARIETY_AUTO")
                self.assertEqual(result["preview"][0]["file_name_re"], expected)
        invalid = self.recommend(["节目.2026-02-30.mp4"])
        self.assertEqual(invalid["key"], "$MEDIA_KEEP")
        self.assertEqual(invalid["preview"][0]["file_name_re"], "节目.2026-02-30.mp4")

    def test_movie_auto_renames_single_movie_and_keeps_subtitle_lang_suffix(self):
        files = ["流浪地球.2023.chs.2160p.mkv", "流浪地球.2023.chs.srt", "流浪地球.2023.eng.srt"]
        result = rules.recommend_rule(files, "流浪地球2", {}, MagicRename, "电影")
        self.assertEqual(result["key"], "$MOVIE_AUTO")
        self.assertEqual(
            [p["file_name_re"] for p in result["preview"]],
            ["流浪地球2.mkv", "流浪地球2.zh-CN.srt", "流浪地球2.en.srt"],
        )

    def test_type_filters_preserve_names(self):
        cases = [("电影.2024.2160p.mkv", "$MEDIA_KEEP"),
                 ("电影.1080p.H265.AAC.5.1.mp4", "$MEDIA_KEEP"),
                 ("字幕.zh-CN.srt", "$MEDIA_KEEP")]
        for name, key in cases:
            with self.subTest(name=name):
                result = self.recommend([name])
                self.assertEqual(result["key"], key)
                self.assertEqual(result["preview"][0]["file_name_re"], name)

    def test_movie_parts_are_not_tv_episodes(self):
        result = self.recommend(["电影.1.mp4", "电影.2.mp4"], "电影")
        self.assertEqual(result["key"], "$MEDIA_KEEP")

    def test_quality_variants_do_not_collapse(self):
        names = ["剧名.S01E01.1080p.mkv", "剧名.S01E01.2160p.mkv"]
        result = self.recommend(names)
        self.assertEqual(result["key"], "$MEDIA_KEEP")
        self.assertEqual([p["file_name_re"] for p in result["preview"]], names)

    def test_compound_episodes_preserve_names(self):
        result = self.recommend(["剧名.S01E01E02.mp4"])
        self.assertEqual(result["key"], "$MEDIA_KEEP")
        self.assertEqual(result["preview"][0]["file_name_re"], "剧名.S01E01E02.mp4")

    def test_variety_excludes_only_explained_bonus_types(self):
        names = ["节目第12期上.mp4", "节目第12期下.mp4", "节目第12期纯享.mp4", "预告.mp4"]
        result = self.recommend(names, "综艺")
        self.assertEqual(result["key"], "$VARIETY_AUTO")
        self.assertEqual(result["matched_count"], 2)
        self.assertIn("排除", result["reason"])
        mixed = self.recommend(names + ["正片13.mp4"], "综艺")
        self.assertEqual(mixed["key"], "$MEDIA_KEEP")

    def test_sequence_preview_resolves_number_variables(self):
        definition = {**rules.PRESET_RULES["$TV_AUTO"], "replace": "{II}.{TASKNAME}.{EPISODE}.{EXT}"}
        result = rules.preview_rule(["E10.mkv", "E02.mkv"], "示例", definition, MagicRename)
        self.assertEqual([p["file_name_re"] for p in result["preview"]], ["02.示例.E10.mkv", "01.示例.E02.mkv"])
        self.assertFalse(result["collision"])

    def test_catalog_contains_clean_variables_without_legacy_duplication(self):
        keys = {variable["key"] for variable in rules.VARIABLES}
        self.assertEqual(len(rules.VARIABLES), 10)
        for expected in ("{TASKNAME}", "{SEASON}", "{EPISODE}", "{VARIETY_TAG}", "{DATE8}", "{PART_CN}", "{LANG_SUFFIX}", "{RESOLUTION}", "{STEM}", "{EXT}"):
            self.assertIn(expected, keys)
        # Legacy variables remain supported by MagicRename even though hidden from UI dropdown
        for legacy in ("{SXX}", "{S}", "{E}", "{DATE}", "{PART}"):
            self.assertIn(legacy, MagicRename.magic_variable)
            self.assertNotIn(legacy, keys)

    def test_legacy_generic_rules_do_not_override_filename_detection(self):
        result = self.recommend(["E29.mkv"], configured={"$TV_REGEX": {"pattern": ".*", "replace": ""}})
        self.assertEqual(result["key"], "$TV_AUTO")

    def test_folders_and_unknown_types(self):
        self.assertIsNone(self.recommend([{"file_name": "01.mp4", "dir": True}])["key"])
        self.assertIsNone(self.recommend(["data.bin"])["key"])

    def test_invalid_payloads(self):
        for files in (None, {}, [None], [""], ["x" * 513]):
            with self.subTest(files=files):
                with self.assertRaises(ValueError):
                    self.recommend(files)

    def test_invalid_custom_rules_do_not_hide_builtins(self):
        result = self.recommend(["E29.mkv"], configured={"$CUSTOM": {"pattern": "[", "replace": ""}})
        self.assertEqual(result["key"], "$TV_AUTO")

    def test_valid_custom_rule_can_be_recommended(self):
        result = self.recommend(["广告-内容.mkv"], configured={"$REMOVE": {"pattern": r"^广告-(.*)$", "replace": r"\1"}})
        self.assertEqual(result["key"], "$REMOVE")
        self.assertEqual(result["preview"][0]["file_name_re"], "内容.mkv")

    def test_variables_and_instance_isolation(self):
        first = MagicRename({"$FIRST": {"pattern": "x", "replace": "y"}})
        first.set_taskname("第3季")
        second = MagicRename()
        self.assertNotIn("$FIRST", second.magic_regex)
        self.assertEqual(second.magic_variable["{TASKNAME}"], "")
        values = rules.format_regex_variables("E03.zh-CN.1080p.srt", "第二季")
        self.assertEqual(values["{SEASON}"], "S02")
        self.assertEqual(values["{EPISODE}"], "E03")
        self.assertEqual(values["{LANG_SUFFIX}"], ".zh-CN")
        self.assertEqual(values["{RESOLUTION}"], "1080p")
        # Video files should NOT get subtitle {LANG_SUFFIX}
        video_vals = rules.format_regex_variables("E03.chs.1080p.mkv", "第二季")
        self.assertEqual(video_vals["{LANG_SUFFIX}"], "")

    def test_literal_stem_and_unrecognised_episode(self):
        rename = MagicRename()
        filename = r"a\b.mkv"
        self.assertEqual(rename.sub(r"^.*\.mkv$", "{STEM}.{EXT}", filename), filename)
        self.assertEqual(rename.sub(r"^.*\.mkv$", "{SEASON}{EPISODE}.{EXT}", "电影.2024.mkv"), "电影.2024.mkv")

    def test_taskname_backslashes_are_literal_in_new_presets(self):
        rename = MagicRename()
        rename.set_taskname(r"节目\1")
        definition = rules.PRESET_RULES["$TV_AUTO"]
        self.assertEqual(rename.sub(definition["pattern"], definition["replace"], "E03.mkv"), r"节目\1.S01E03.mkv")

    def test_legacy_presets_remain_compatible(self):
        rename = MagicRename()
        rename.set_taskname("示例")
        for legacy_key in ("$TV_EPISODE", "$TV_SEASON_EPISODE", "$VARIETY_DATE", "$SUBTITLE_FILES", "$TV_REGEX"):
            self.assertIn(legacy_key, rename.magic_regex)
        pattern, replace = rename.magic_regex_conv("$TV_REGEX", "")
        self.assertEqual(rename.sub(pattern, replace, "Peppa.Season.4.E04.mp4"), "S4E04.mp4")
        p2, r2 = rename.magic_regex_conv("$TV_EPISODE", "")
        self.assertEqual(rename.sub(p2, r2, "E09.mkv"), "示例.S01E09.mkv")

    def test_cjk_attached_episodes_and_movie_sequel_safety(self):
        rename = MagicRename()
        rename.set_taskname("小猪佩奇")
        pattern, replace = rename.magic_regex_conv("$TV_AUTO", "")
        self.assertEqual(rename.sub(pattern, replace, "小猪佩奇第八季中文12.mp4"), "小猪佩奇.S08E12.mp4")
        self.assertEqual(rename.sub(pattern, replace, "小猪佩奇6中文17.mp4"), "小猪佩奇.S01E17.mp4")
        self.assertEqual(rename.sub(pattern, replace, "庆余年01.mp4"), "小猪佩奇.S01E01.mp4")
        # Movie sequel with year must NOT match $TV_AUTO
        self.assertIsNone(re.search(pattern, "流浪地球2.2023.2160p.mkv"))

    def test_bare_episode_with_copy_suffix_and_dot_resolution(self):
        rename = MagicRename()
        rename.set_taskname("剑来")
        rename.set_subdir("S1")
        pattern, replace = rename.magic_regex_conv("$TV_AUTO", "")
        self.assertEqual(rename.sub(pattern, replace, "01 4K.mkv"), "剑来.S01E01.mkv")
        self.assertEqual(rename.sub(pattern, replace, "02(1).mp4"), "剑来.S01E02.mp4")
        self.assertEqual(rename.sub(pattern, replace, "05. 4K(1).mp4"), "剑来.S01E05.mp4")
        self.assertEqual(rename.sub(pattern, replace, "13.4k.mp4"), "剑来.S01E13.mp4")
        self.assertEqual(rename.sub(pattern, replace, "13.1080p.mp4"), "剑来.S01E13.mp4")
        self.assertEqual(rename.sub(pattern, replace, "剑来.2024.01.1080p.mkv"), "剑来.S01E01.mkv")
        # Matching external subtitles should rename alongside episodes with language suffix
        self.assertEqual(rename.sub(pattern, replace, "01.chs.srt"), "剑来.S01E01.zh-CN.srt")
        self.assertEqual(rename.sub(pattern, replace, "01.ass"), "剑来.S01E01.ass")
        # Audio channel decimals & half-episodes (12.5 / 8.5) must NOT be misread as E05/E01
        self.assertIsNone(re.search(pattern, "Movie.AAC.5.1.mkv"))
        self.assertIsNone(re.search(pattern, "Movie.AAC.2.0.mkv"))
        self.assertIsNone(re.search(pattern, "12.5.mp4"))
        self.assertIsNone(re.search(pattern, "Show.8.5.mkv"))
        self.assertEqual(rules.format_regex_variables("Movie.DDP2.0.mkv")["{EPISODE}"], "")
        # Default-S01 filename typo inside explicit S2 folder should follow S2
        rename.set_subdir("S2")
        self.assertEqual(rename.sub(pattern, replace, "S01E20 4K.mp4"), "剑来.S02E20.mp4")
        self.assertEqual(rename.sub(pattern, replace, "S02E01.mp4"), "剑来.S02E01.mp4")


if __name__ == "__main__":
    unittest.main()
