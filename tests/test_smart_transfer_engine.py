"""End-to-end tests for dynamic filtering, multi-season organization, recursive rename, and Flask APIs."""

import contextlib
import copy
import importlib.util
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

OVERLAY_DIR = Path(os.environ.get("QAS_APP_ROOT", Path(__file__).resolve().parent.parent / "overlay"))
sys.path.insert(0, str(OVERLAY_DIR))
import quark_auto_save as core


def make_file(fid, name, updated=10, is_dir=False):
    item = {"fid": fid, "dir": is_dir, "file_name": name, "updated_at": updated}
    if not is_dir:
        item["share_fid_token"] = f"tok-{fid}"
        item["obj_category"] = "video"
    return item


class SmartTransferEngineTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(
            patch("requests.sessions.Session.request", side_effect=AssertionError("Real network forbidden"))
        )
        self.stack.enter_context(patch.dict(core.CONFIG_DATA, {"magic_regex": {}}, clear=True))
        self.account = core.Quark("fixture")
        self.account.is_active = True
        self.account.get_stoken = Mock(return_value={"status": 200, "data": {"stoken": "st"}})
        self.account.rename = Mock(return_value={"code": 0})
        self.account.query_task = Mock(side_effect=self._query)

        # In-memory virtual Quark drive & share tree
        self.share_tree = {}
        self.drive_dirs = {"/NAS/电视剧/测试剧": "dir-root"}
        self.drive_files = {"dir-root": []}
        self.dir_counter = 0
        self.last_saved = []
        self.save_history = []

        self.account.get_detail = Mock(side_effect=self._get_detail)
        self.account.get_fids = Mock(side_effect=self._get_fids)
        self.account.mkdir = Mock(side_effect=self._mkdir)
        self.account.ls_dir = Mock(side_effect=self._ls_dir)
        self.account.save_file = Mock(side_effect=self._save)

    def _get_detail(self, pwd_id, stoken, pdir_fid, **kwargs):
        return {"code": 0, "data": {"list": copy.deepcopy(self.share_tree.get(pdir_fid, []))}}

    def _get_fids(self, paths):
        result = []
        for p in paths:
            if p in self.drive_dirs:
                result.append({"file_path": p, "fid": self.drive_dirs[p]})
        return result

    def _mkdir(self, dir_path):
        self.dir_counter += 1
        fid = f"dir-new-{self.dir_counter}"
        self.drive_dirs[dir_path] = fid
        self.drive_files[fid] = []
        return {"code": 0, "data": {"fid": fid}}

    def _ls_dir(self, pdir_fid, **kwargs):
        return {"code": 0, "data": {"list": copy.deepcopy(self.drive_files.get(pdir_fid, []))}}

    def _save(self, fids, tokens, to_pdir_fid, pwd_id, stoken):
        self.last_saved = list(fids)
        self.save_history.append((to_pdir_fid, list(fids)))
        return {"code": 0, "data": {"task_id": "t1"}}

    def _query(self, task_id):
        return {
            "code": 0,
            "data": {"save_as": {"save_as_top_fids": [f"saved-{fid}" for fid in self.last_saved]}},
        }

    def run_task(self, task):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.account.do_save_task(task)

    def test_ongoing_show_same_folder_multi_language_updates_automatically(self):
        # Day 1: E01 mandarin + E01 cantonese + trailer
        self.share_tree["root"] = [
            make_file("m1", "测试剧.E01.国语.mkv", 20),
            make_file("c1", "测试剧.E01.粤语.mkv", 19),
            make_file("tr1", "测试剧.E01.预告.mp4", 18),
        ]
        task = {
            "taskname": "测试剧",
            "shareurl": "https://pan.quark.cn/s/abc#/list/share/root",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_EPISODE",
            "replace": "",
            "lang_prefer": "mandarin",
            "exclude_extras": True,
        }
        # Extract url returns pdir_fid="root" via mock
        self.account.extract_url = Mock(return_value=("abc", "", "root", []))

        res1 = self.run_task(task)
        self.assertTrue(res1)
        self.assertEqual(self.save_history, [("dir-root", ["m1"])])
        self.assertEqual(
            [c.args for c in self.account.rename.call_args_list],
            [("saved-m1", "测试剧.S01E01.mkv")],
        )

        # Simulate saved file now present in drive
        self.drive_files["dir-root"].append({"file_name": "测试剧.S01E01.mkv", "dir": False})
        self.save_history.clear()
        self.account.rename.reset_mock()

        # Day 2: E02 mandarin + E02 cantonese added to share
        self.share_tree["root"].insert(0, make_file("m2", "测试剧.E02.国语.mkv", 22))
        self.share_tree["root"].insert(1, make_file("c2", "测试剧.E02.粤语.mkv", 21))

        res2 = self.run_task(task)
        self.assertTrue(res2)
        self.assertEqual(self.save_history, [("dir-root", ["m2"])])
        self.assertEqual(
            [c.args for c in self.account.rename.call_args_list],
            [("saved-m2", "测试剧.S01E02.mkv")],
        )

    def test_multi_season_and_split_language_folders_organize_into_season_dirs(self):
        self.share_tree["root"] = [
            make_file("d-s1", "第一季", is_dir=True),
            make_file("d-s2", "第二季", is_dir=True),
            make_file("d-ext", "花絮特辑", is_dir=True),
        ]
        self.share_tree["d-s1"] = [
            make_file("d-s1-cn", "国语版", is_dir=True),
            make_file("d-s1-hk", "粤语版", is_dir=True),
        ]
        self.share_tree["d-s1-cn"] = [make_file("f-s1-01", "01.mp4", 10)]
        self.share_tree["d-s1-hk"] = [make_file("f-s1-01-hk", "01.mp4", 10)]
        self.share_tree["d-s2"] = [
            make_file("f-s2-01-cn", "01.国语.mkv", 10),
            make_file("f-s2-01-hk", "01.粤语.mkv", 10),
        ]
        self.share_tree["d-ext"] = [make_file("f-ext", "01.mp4", 10)]

        task = {
            "taskname": "测试剧",
            "shareurl": "https://pan.quark.cn/s/abc#/list/share/root",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_NUMBER",
            "replace": "",
            "lang_prefer": "mandarin",
            "exclude_extras": True,
            "organize_seasons": True,
        }
        self.account.extract_url = Mock(return_value=("abc", "", "root", []))

        res = self.run_task(task)
        self.assertTrue(res)

        # Verify ONLY Season 01 & Season 02 created (no 国语版/粤语版/花絮特辑 folders!)
        self.assertIn("/NAS/电视剧/测试剧/Season 01", self.drive_dirs)
        self.assertIn("/NAS/电视剧/测试剧/Season 02", self.drive_dirs)
        self.assertNotIn("/NAS/电视剧/测试剧/第一季", self.drive_dirs)
        self.assertNotIn("/NAS/电视剧/测试剧/花絮特辑", self.drive_dirs)

        s1_fid = self.drive_dirs["/NAS/电视剧/测试剧/Season 01"]
        s2_fid = self.drive_dirs["/NAS/电视剧/测试剧/Season 02"]
        self.assertEqual(self.save_history, [(s1_fid, ["f-s1-01"]), (s2_fid, ["f-s2-01-cn"])])
        self.assertEqual(
            [c.args for c in self.account.rename.call_args_list],
            [("saved-f-s1-01", "测试剧.S01E01.mp4"), ("saved-f-s2-01-cn", "测试剧.S02E01.mkv")],
        )

    def test_flat_multi_season_filenames_organize_into_season_dirs(self):
        self.share_tree["root"] = [
            make_file("s1e1", "测试剧.S01E01.1080p.mkv", 12),
            make_file("s2e1", "测试剧.S02E01.1080p.mkv", 11),
        ]
        task = {
            "taskname": "测试剧",
            "shareurl": "https://pan.quark.cn/s/abc#/list/share/root",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_SEASON_EPISODE",
            "replace": "",
            "organize_seasons": True,
        }
        self.account.extract_url = Mock(return_value=("abc", "", "root", []))

        res = self.run_task(task)
        self.assertTrue(res)
        s1_fid = self.drive_dirs["/NAS/电视剧/测试剧/Season 01"]
        s2_fid = self.drive_dirs["/NAS/电视剧/测试剧/Season 02"]
        self.assertEqual(self.save_history, [(s1_fid, ["s1e1"]), (s2_fid, ["s2e1"])])
        self.assertEqual(
            [c.args for c in self.account.rename.call_args_list],
            [("saved-s1e1", "测试剧.S01E01.mkv"), ("saved-s2e1", "测试剧.S02E01.mkv")],
        )

    def test_recursive_rename_preserves_subdir_and_inherits_season(self):
        self.share_tree["root"] = [
            make_file("d-s1", "第一季", is_dir=True),
            make_file("d-s2", "第二季", is_dir=True),
        ]
        self.share_tree["d-s1"] = [make_file("ep1", "01.mp4", 10)]
        self.share_tree["d-s2"] = [make_file("ep2", "01.mp4", 10)]
        task = {
            "taskname": "测试剧",
            "shareurl": "https://pan.quark.cn/s/abc#/list/share/root",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_NUMBER",
            "replace": "",
            "recursive_rename": True,
        }
        self.account.extract_url = Mock(return_value=("abc", "", "root", []))

        res = self.run_task(task)
        self.assertTrue(res)
        s1_fid = self.drive_dirs["/NAS/电视剧/测试剧/第一季"]
        s2_fid = self.drive_dirs["/NAS/电视剧/测试剧/第二季"]
        self.assertEqual(self.save_history, [(s1_fid, ["ep1"]), (s2_fid, ["ep2"])])
        self.assertEqual(
            [c.args for c in self.account.rename.call_args_list],
            [("saved-ep1", "测试剧.S01E01.mp4"), ("saved-ep2", "测试剧.S02E01.mp4")],
        )

    def test_single_folder_unwrap_inherits_season_from_wrapper_folder(self):
        self.share_tree["root"] = [make_file("d-s2", "第二季", is_dir=True)]
        self.share_tree["d-s2"] = [make_file("ep1", "01.mp4", 10)]
        task = {
            "taskname": "测试剧",
            "shareurl": "https://pan.quark.cn/s/abc#/list/share/root",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_NUMBER",
            "replace": "",
            "recursive_rename": True,
        }
        self.account.extract_url = Mock(return_value=("abc", "", "root", []))

        res = self.run_task(task)
        self.assertTrue(res)
        self.assertEqual(self.save_history, [("dir-root", ["ep1"])])
        self.assertEqual(
            [c.args for c in self.account.rename.call_args_list],
            [("saved-ep1", "测试剧.S02E01.mp4")],
        )

    def test_webhooks_sent_on_saved_and_share_invalid(self):
        self.share_tree["root"] = [make_file("ep1", "E01.mkv", 10)]
        task = {
            "taskname": "测试剧",
            "shareurl": "https://pan.quark.cn/s/abc#/list/share/root",
            "savepath": "/NAS/电视剧/测试剧",
            "pattern": "$TV_EPISODE",
            "replace": "",
        }
        self.account.extract_url = Mock(return_value=("abc", "", "root", []))
        with patch.object(core, "send_nas_hub_webhook") as wh:
            self.run_task(task)
            wh.assert_called_once()
            self.assertEqual(wh.call_args.args[0], "media.saved")

        self.account.get_stoken = Mock(return_value={"status": 404, "message": "分享已失效"})
        with patch.object(core, "send_nas_hub_webhook") as wh:
            self.run_task(copy.deepcopy(task))
            wh.assert_called_once()
            self.assertEqual(wh.call_args.args[0], "media.share_invalid")


backend_path = Path(os.environ.get("QAS_BACKEND_PATH", OVERLAY_DIR / "app" / "run.py"))
sys.path.insert(0, str(backend_path.parent))
spec = importlib.util.spec_from_file_location("smart_filter_backend_under_test", backend_path)
backend = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = backend
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(backend)


class SmartFilterApiTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(
            patch("requests.sessions.Session.request", side_effect=AssertionError("Real network forbidden"))
        )
        backend.config_data = {
            "webui": {"username": "u", "password": "p"},
            "cookie": ["fixture"],
            "tasklist": [],
            "crontab": "0 8 * * *",
        }
        backend.task_plugins_config_default = {}
        backend.app.config["TESTING"] = True
        self.client = backend.app.test_client()
        with self.client.session_transaction() as sess:
            sess["token"] = backend.get_login_token()

    def test_regex_presets_includes_languages(self):
        resp = self.client.get("/regex_presets")
        self.assertEqual(resp.status_code, 200)
        langs = {item["key"] for item in resp.json["data"]["languages"]}
        self.assertTrue({"mandarin", "cantonese", "japanese", "english", "korean"}.issubset(langs))

    def test_regex_recommend_and_preview_apply_task_filters_and_subdir_path(self):
        files = ["01.国语.mkv", "01.粤语.mkv", "02.国语.mkv", "02.粤语.mkv"]
        resp = self.client.post(
            "/regex_recommend",
            json={
                "files": files,
                "taskname": "港剧",
                "subdir_path": "/第二季",
                "task": {"lang_prefer": "mandarin"},
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json["data"]["key"], "$TV_AUTO")
        self.assertEqual(resp.json["data"]["preview"][0]["file_name_re"], "港剧.S02E01.mkv")

        prev = self.client.post(
            "/regex_preview",
            json={
                "files": files,
                "taskname": "港剧",
                "pattern": "$TV_NUMBER",
                "replace": "",
                "subdir_path": "/第二季",
                "task": {"lang_prefer": "mandarin"},
            },
        )
        self.assertEqual(prev.status_code, 200)
        self.assertFalse(prev.json["data"]["collision"])
        self.assertEqual(prev.json["data"]["matched_count"], 2)

    def test_invalid_filter_fields_return_400(self):
        bad_task = {
            "taskname": "剧",
            "shareurl": "https://pan.quark.cn/s/abc",
            "savepath": "/NAS/电视剧/剧",
            "exclude_extras": "not-a-bool",
        }
        self.assertEqual(self.client.post("/update", json={"tasklist": [bad_task]}).status_code, 400)
        self.assertEqual(self.client.post("/api/add_task", json=bad_task).status_code, 400)

    def test_preview_transfer_plan_api_auth_validation_and_dry_run(self):
        anon = backend.app.test_client()
        self.assertEqual(anon.post("/preview_transfer_plan", json={}).status_code, 401)

        missing_url = self.client.post("/preview_transfer_plan", json={"task": {"taskname": "剧"}})
        self.assertEqual(missing_url.status_code, 400)

        fake_tree = {
            "": [
                {"fid": "d_cn", "file_name": "国语版", "dir": True},
                {"fid": "d_hk", "file_name": "粤语版", "dir": True},
            ],
            "d_cn": [{"fid": "f1", "file_name": "E01.mp4", "dir": False, "updated_at": 1}],
            "d_hk": [{"fid": "f2", "file_name": "E01.mp4", "dir": False, "updated_at": 1}],
        }

        class FakeQuark:
            def extract_url(self, url):
                return ("pwd123", "", "", [])

            def get_stoken(self, pwd_id, passcode):
                return {"status": 200, "data": {"stoken": "tok_xyz"}}

            def get_detail(self, pwd_id, stoken, pdir_fid=""):
                return {"code": 0, "data": {"list": fake_tree.get(pdir_fid, [])}}

        with patch.object(backend, "Quark", FakeQuark), patch.object(
            backend, "_resolve_alist_save_mount_path", return_value="/NAS-Root"
        ):
            resp = self.client.post(
                "/preview_transfer_plan",
                json={
                    "shareurl": "https://pan.quark.cn/s/pwd123",
                    "task": {
                        "taskname": "示例剧",
                        "savepath": "/NAS/电视剧/示例剧",
                        "pattern": "$TV_AUTO",
                        "replace": "",
                        "lang_prefer": "mandarin",
                        "exclude_extras": True,
                        "organize_seasons": True,
                        "recursive_rename": True,
                        "addition": {"alist_sync": {"enable": True, "save_path": "/电视剧/示例剧"}},
                    },
                    "magic_regex": {},
                },
            )
        self.assertEqual(resp.status_code, 200)
        data = resp.json["data"]
        self.assertEqual(data["stoken"], "tok_xyz")
        self.assertEqual(data["detected_languages"], ["mandarin", "cantonese"])
        self.assertEqual(data["summary"]["transfer_count"], 1)
        self.assertEqual(data["summary"]["dir_skipped_count"], 1)
        transferred = [it for it in data["items"] if it["status"] == "transfer"]
        self.assertEqual(transferred[0]["quark_path"], "/NAS/电视剧/示例剧/Season 01/示例剧.S01E01.mp4")
        self.assertEqual(transferred[0]["nas_path"], "/NAS-Root/电视剧/示例剧/Season 01/示例剧.S01E01.mp4")


if __name__ == "__main__":
    unittest.main()
