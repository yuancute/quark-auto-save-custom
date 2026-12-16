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
        self.assertEqual(len(rules.PRESETS), 13)
        for preset in rules.PRESETS:
            with self.subTest(key=preset["key"]):
                re.compile(preset["pattern"])

    def test_episode_formats(self):
        cases = [("E29.mkv", "$TV_EPISODE", "示例.S01E29.mkv"),
                 ("剧名.S02E03.1080p.mkv", "$TV_SEASON_EPISODE", "示例.S02E03.mkv"),
                 ("ShowS2E3.MP4", "$TV_SEASON_EPISODE", "示例.S02E03.MP4"),
                 ("Peppa.Season.10.E04.mp4", "$TV_SEASON_WORD", "示例.S10E04.mp4"),
                 ("Season 2 Episode 3.mkv", "$TV_SEASON_WORD", "示例.S02E03.mkv"),
                 ("第二季第十二集.mp4", "$TV_CHINESE_EPISODE", "示例.S02E12.mp4"),
                 ("第4话.mp4", "$TV_CHINESE_EPISODE", "示例.S01E04.mp4"),
                 ("01.avi", "$TV_NUMBER", "示例.S01E01.avi")]
        for name, key, renamed in cases:
            with self.subTest(name=name):
                result = self.recommend([name])
                self.assertEqual(result["key"], key)
                self.assertEqual(result["preview"][0]["file_name_re"], renamed)

    def test_fansub_numbering(self):
        names = ["[字幕组]剧名 - 03 [1080p].mkv", "[字幕组]剧名 - 04 [1080p].mkv"]
        result = self.recommend(names, "动漫")
        self.assertEqual(result["key"], "$TV_NUMBER")
        self.assertEqual([p["file_name_re"] for p in result["preview"]], ["示例.S01E03.mkv", "示例.S01E04.mkv"])

    def test_variety_periods_and_parts(self):
        result = self.recommend(["节目.第十二期（上）.mp4", "节目.第十二期（下）.mp4"])
        self.assertEqual(result["key"], "$VARIETY_EPISODE")
        self.assertEqual([p["file_name_re"] for p in result["preview"]], ["示例.第12期上.mp4", "示例.第12期下.mp4"])

    def test_date_formatting(self):
        for name, expected in [("节目.2026-11-4（下）.mp4", "示例.20261104下.mp4"),
                               ("节目.20240229.mp4", "示例.20240229.mp4")]:
            with self.subTest(name=name):
                result = self.recommend([name], "综艺")
                self.assertEqual(result["key"], "$VARIETY_DATE")
                self.assertEqual(result["preview"][0]["file_name_re"], expected)
        invalid = self.recommend(["节目.2026-02-30.mp4"])
        self.assertEqual(invalid["preview"][0]["file_name_re"], "节目.2026-02-30.mp4")

    def test_type_filters_preserve_names(self):
        cases = [("电影.2024.2160p.mkv", "$MOVIE_YEAR"), ("电影.1080p.H265.AAC.5.1.mp4", "$VIDEO_FILES"),
                 ("字幕.zh-CN.srt", "$SUBTITLE_FILES"), ("歌曲.flac", "$AUDIO_FILES"),
                 ("打包.tar.gz", "$ARCHIVE_FILES"), ("小说.epub", "$DOCUMENT_FILES")]
        for name, key in cases:
            with self.subTest(name=name):
                result = self.recommend([name])
                self.assertEqual(result["key"], key)
                self.assertEqual(result["preview"][0]["file_name_re"], name)

    def test_movie_parts_are_not_tv_episodes(self):
        result = self.recommend(["电影.1.mp4", "电影.2.mp4"], "电影")
        self.assertEqual(result["key"], "$VIDEO_FILES")

    def test_quality_variants_do_not_collapse(self):
        names = ["剧名.S01E01.1080p.mkv", "剧名.S01E01.2160p.mkv"]
        result = self.recommend(names)
        self.assertEqual(result["key"], "$VIDEO_FILES")
        self.assertEqual([p["file_name_re"] for p in result["preview"]], names)

    def test_mixed_and_compound_episodes_preserve_names(self):
        for files in (["剧名.S01E01.mp4", "第2集.mp4"], ["剧名.S01E01E02.mp4"]):
            with self.subTest(files=files):
                result = self.recommend(files)
                self.assertEqual(result["key"], "$VIDEO_FILES")

    def test_all_episode_files_must_match_even_when_only_one_differs(self):
        names = [f"E{episode:02d}.mkv" for episode in range(1, 13)] + ["第十三集.mkv"]
        result = self.recommend(names)
        self.assertEqual(result["key"], "$VIDEO_FILES")
        self.assertEqual(result["matched_count"], len(names))

    def test_variety_excludes_only_explained_bonus_types(self):
        names = ["节目第12期上.mp4", "节目第12期下.mp4", "节目第12期纯享.mp4", "预告.mp4"]
        result = self.recommend(names, "综艺")
        self.assertEqual(result["key"], "$VARIETY_EPISODE")
        self.assertEqual(result["matched_count"], 2)
        self.assertIn("排除", result["reason"])
        mixed = self.recommend(names + ["正片13.mp4"], "综艺")
        self.assertEqual(mixed["key"], "$VIDEO_FILES")

    def test_sequence_preview_resolves_number_variables(self):
        definition = {**rules.PRESET_RULES["$TV_EPISODE"], "replace": "{II}.{TASKNAME}.{EPISODE}.{EXT}"}
        result = rules.preview_rule(["E10.mkv", "E02.mkv"], "示例", definition, MagicRename)
        self.assertEqual([p["file_name_re"] for p in result["preview"]], ["02.示例.E10.mkv", "01.示例.E02.mkv"])
        self.assertFalse(result["collision"])

    def test_catalog_contains_existing_and_new_variables(self):
        keys = {variable["key"] for variable in rules.VARIABLES}
        self.assertTrue(set(MagicRename.magic_variable).issubset(keys))
        self.assertTrue(set(rules.EXTRA_VARIABLE_KEYS).issubset(keys))

    def test_legacy_generic_rules_do_not_override_filename_detection(self):
        result = self.recommend(["E29.mkv"], configured={"$TV_REGEX": {"pattern": ".*", "replace": ""}})
        self.assertEqual(result["key"], "$TV_EPISODE")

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
        self.assertEqual(result["key"], "$TV_EPISODE")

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

    def test_literal_stem_and_unrecognised_episode(self):
        rename = MagicRename()
        filename = r"a\b.mkv"
        self.assertEqual(rename.sub(r"^.*\.mkv$", "{STEM}.{EXT}", filename), filename)
        self.assertEqual(rename.sub(r"^.*\.mkv$", "{SEASON}{EPISODE}.{EXT}", "电影.2024.mkv"), "电影.2024.mkv")

    def test_taskname_backslashes_are_literal_in_new_presets(self):
        rename = MagicRename()
        rename.set_taskname(r"节目\1")
        definition = rules.PRESET_RULES["$TV_EPISODE"]
        self.assertEqual(rename.sub(definition["pattern"], definition["replace"], "E03.mkv"), r"节目\1.S01E03.mkv")

    def test_legacy_tv_rule_is_preserved(self):
        legacy = {"pattern": r".*?(?:([Ss]\d{1,2})|([Ss])eason[.\-_ ]*(\d{1,2}))?(?:[第EePpXx.\-_\( ]{1,2}|^)(\d{1,3})(?!\d).*?\.(mp4|mkv)", "replace": r"\1\2\3E\4.\5"}
        rename = MagicRename({"$TV_REGEX": legacy})
        pattern, replace = rename.magic_regex_conv("$TV_REGEX", "")
        self.assertEqual(rename.sub(pattern, replace, "Peppa.Season.4.E04.mp4"), "S4E04.mp4")


if __name__ == "__main__":
    unittest.main()
