"""Exercise source selection through the real transfer engine and Flask routes."""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(os.environ.get("QAS_MAIN_PATH", Path(__file__).with_name("quark_auto_save.py"))).parent))
import quark_auto_save as core


def files():
    return [
        {"fid": "extras", "dir": True, "file_name": "Extras", "updated_at": 15},
        *[{"fid": fid, "dir": False, "file_name": name, "updated_at": updated,
           "share_fid_token": "token-" + fid, "obj_category": "video"}
          for fid, name, updated in [("cn01", "01.国语.mkv", 14), ("en01", "01.英语.mkv", 13),
                                     ("cn02", "02.国语.mkv", 12), ("en02", "02.英语.mkv", 11)]],
    ]


def task(**overrides):
    return {"taskname": "示例", "shareurl": "https://pan.quark.cn/s/abc#/list/share/folder",
            "savepath": "/NAS/儿童/示例", "pattern": "$TV_NUMBER", "replace": "",
            "enddate": "2099-01-15", "runweek": [1, 2, 3, 4, 5, 6, 7], **overrides}


class TransferSelectionTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("Real network forbidden")))
        self.stack.enter_context(patch.dict(core.CONFIG_DATA, {"magic_regex": {}}, clear=True))
        self.account = core.Quark("fixture")
        self.account.is_active = True
        self.account.get_stoken = Mock(return_value={"status": 200, "data": {"stoken": "fixture"}})
        self.account.get_detail = Mock(return_value={"data": {"list": files()}})
        self.account.get_fids = Mock(return_value=[{"fid": "destination"}])
        self.account.ls_dir = Mock(return_value={"data": {"list": []}})
        self.account.rename = Mock(return_value={"code": 0})
        self.account.update_savepath_fid = Mock()
        self.account.save_file = Mock(side_effect=self.save)
        self.account.query_task = Mock(side_effect=self.query)
        self.saved_fids = []

    def save(self, fids, tokens, destination, share, stoken):
        self.saved_fids = list(fids)
        return {"code": 0, "data": {"task_id": "fixture"}}

    def query(self, task_id):
        return {"code": 0, "data": {"save_as": {"save_as_top_fids": ["saved-" + fid for fid in self.saved_fids]}}}

    def run_task(self, current):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.account.do_save_task(current)

    def test_only_selected_mandarin_files_reach_save_and_rename(self):
        result = self.run_task(task(selected_fids=["cn01", "cn02"]))
        self.assertEqual(self.saved_fids, ["cn01", "cn02"])
        self.assertEqual([call.args for call in self.account.rename.call_args_list],
                         [("saved-cn01", "示例.S01E01.mkv"), ("saved-cn02", "示例.S01E02.mkv")])
        self.assertEqual(result.size(1), 2)

    def test_absent_and_empty_selections_keep_all_matching_files(self):
        for current in [task(), task(selected_fids=[])]:
            with self.subTest(current=current):
                self.run_task(current)
                self.assertEqual(self.saved_fids, ["cn01", "en01", "cn02", "en02"])

    def test_selection_also_obeys_regex(self):
        self.run_task(task(selected_fids=["cn01", "en01"], pattern=r"^\d+\.国语\.mkv$", replace=""))
        self.assertEqual(self.saved_fids, ["cn01"])

    def test_an_unselected_starting_file_still_stops_older_selected_files(self):
        self.run_task(task(selected_fids=["cn01", "cn02"], startfid="en01"))
        self.assertEqual(self.saved_fids, ["cn01"])

    def test_the_selected_starting_file_is_included(self):
        self.run_task(task(selected_fids=["cn01", "cn02"], startfid="cn02"))
        self.assertEqual(self.saved_fids, ["cn01", "cn02"])

    def test_only_selected_files_receive_sequence_numbers(self):
        self.run_task(task(selected_fids=["cn01", "cn02"], replace="{II}.{TASKNAME}.{EPISODE}.{EXT}"))
        self.assertEqual([call.args[1] for call in self.account.rename.call_args_list],
                         ["01.示例.E01.mkv", "02.示例.E02.mkv"])

    def test_missing_selection_keeps_restriction_and_logs(self):
        current = task(selected_fids=["removed"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertFalse(self.account.do_save_task(current))
        self.account.save_file.assert_not_called()
        self.assertEqual(current["selected_fids"], ["removed"])
        self.assertIn("未在当前目录中找到", output.getvalue())

    def test_empty_share_keeps_the_selection_without_banning_the_task(self):
        self.account.get_detail.return_value = {"data": {"list": []}}
        current = task(selected_fids=["removed"])
        self.assertFalse(self.run_task(current))
        self.assertNotIn("shareurl_ban", current)
        self.account.save_file.assert_not_called()

    def test_folder_ids_cannot_enable_recursive_or_resave_operations(self):
        self.run_task(task(selected_fids=["extras"], update_subdir=".*", update_subdir_resave_mode=True))
        self.account.save_file.assert_not_called()
        self.account.get_detail.assert_called_once()

    def test_existing_destination_and_extension_rules_still_apply(self):
        self.account.ls_dir.return_value = {"data": {"list": [{"file_name": "示例.S01E01.mp4"}]}}
        self.run_task(task(selected_fids=["cn01"], ignore_extension=True))
        self.account.save_file.assert_not_called()

    def test_invalid_selection_is_rejected_before_any_share_request(self):
        for selection in [None, "cn01", [1], [""], ["  "]]:
            with self.subTest(selection=selection):
                self.assertIsNone(self.run_task(task(selected_fids=selection)))
        self.account.get_stoken.assert_not_called()

    def test_scheduled_configuration_and_manual_environment_use_the_same_selection(self):
        current = task(selected_fids=["cn01"])
        config = {"cookie": ["fixture"], "plugins": {}, "tasklist": [current], "magic_regex": {}}
        self.account.get_detail.return_value["data"]["list"].insert(1,
            {"fid": "cn03", "dir": False, "file_name": "03.国语.mkv", "updated_at": 16,
             "share_fid_token": "token-cn03", "obj_category": "video"})
        self.stack.enter_context(patch.object(core.Config, "read_json", return_value=config))
        self.stack.enter_context(patch.object(core.Config, "write_json"))
        self.stack.enter_context(patch.object(core.Config, "breaking_change_update"))
        self.stack.enter_context(patch.object(core.Config, "load_plugins", return_value=({}, {}, {})))
        self.stack.enter_context(patch.object(core, "Quark", return_value=self.account))
        self.stack.enter_context(patch.object(core, "verify_account"))
        self.stack.enter_context(patch.object(core, "do_sign"))
        self.stack.enter_context(patch.object(core, "send_ql_notify"))
        self.stack.enter_context(patch.object(core.os.path, "exists", return_value=True))
        self.stack.enter_context(patch.object(core.sys, "argv", ["fixture", "/fixture.json"]))
        for environment in [{}, {"TASKLIST": json.dumps([current])}]:
            with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True), contextlib.redirect_stdout(io.StringIO()):
                core.main()
                self.assertEqual(self.saved_fids, ["cn01"])
        self.assertEqual(current["selected_fids"], ["cn01"])


backend_path = Path(os.environ.get("QAS_BACKEND_PATH", Path(__file__).with_name("run.py")))
sys.path.insert(0, str(backend_path.parent))
spec = importlib.util.spec_from_file_location("file_selection_backend_under_test", backend_path)
backend = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = backend
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(backend)


class SelectionApiTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch("requests.sessions.Session.request", side_effect=AssertionError("Real network forbidden")))
        self.account = Mock()
        self.account.extract_url.return_value = ("abc", "", "folder", [])
        self.account.get_stoken.return_value = {"status": 200, "data": {"stoken": "fixture"}}
        self.account.get_detail.side_effect = lambda *args, **kwargs: {"code": 0, "data": {"list": files()}}
        self.account.get_fids.return_value = [{"fid": "destination"}]
        self.account.ls_dir.return_value = {"data": {"list": []}}
        self.quark = self.stack.enter_context(patch.object(backend, "Quark", return_value=self.account))
        self.write = self.stack.enter_context(patch.object(backend.Config, "write_json"))
        self.stack.enter_context(patch.object(backend, "reload_tasks", return_value=True))
        backend.config_data = {"webui": {"username": "fixture", "password": "fixture"}, "cookie": ["fixture"],
                               "tasklist": [], "crontab": "0 8,18,20 * * *"}
        backend.task_plugins_config_default = {}
        backend.app.config["TESTING"] = True
        self.client = backend.app.test_client()
        with self.client.session_transaction() as session:
            session["token"] = backend.get_login_token()

    def share_preview(self, current):
        response = self.client.post("/get_share_detail", json={"shareurl": current["shareurl"], "task": current, "magic_regex": {}})
        self.assertEqual(response.status_code, 200)
        return response.json["data"]

    def test_selection_survives_save_and_data_reload(self):
        current = task(selected_fids=["cn01", "cn02"])
        response = self.client.post("/update", json={"tasklist": [current]})
        self.assertTrue(response.json["success"])
        self.write.assert_called_once()
        self.stack.enter_context(patch.object(backend.Config, "read_json", side_effect=lambda path: copy.deepcopy(backend.config_data)))
        data = self.client.get("/data").json["data"]
        self.assertEqual(data["tasklist"], [current])
        self.assertEqual(data["crontab"], "0 8,18,20 * * *")

    def test_add_task_accepts_selection_and_preserves_other_fields(self):
        current = task(selected_fids=["cn01"])
        response = self.client.post("/api/add_task", json=current)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(backend.config_data["tasklist"][0]["selected_fids"], ["cn01"])
        self.assertEqual(backend.config_data["tasklist"][0]["enddate"], "2099-01-15")

    def test_invalid_selection_rejected_before_writes_network_or_subprocess(self):
        with patch.object(backend.subprocess, "Popen", side_effect=AssertionError("Real worker forbidden")):
            for selection in [None, "cn01", [1], [""]]:
                for route in ["/update", "/api/add_task", "/run_script_now", "/get_share_detail"]:
                    with self.subTest(route=route, selection=selection):
                        current = task(selected_fids=selection)
                        payload = {"tasklist": [current]} if route in {"/update", "/run_script_now"} else current if route == "/api/add_task" else {"task": current}
                        self.assertEqual(self.client.post(route, json=payload).status_code, 400)
        self.write.assert_not_called()
        self.quark.assert_not_called()

    def test_manual_worker_receives_the_selection(self):
        process = Mock(stdout=io.StringIO(""))
        current = task(selected_fids=["cn01"])
        with patch.object(backend.subprocess, "Popen", return_value=process) as popen:
            response = self.client.post("/run_script_now", json={"tasklist": [current]})
            self.assertIn("[DONE]", response.get_data(as_text=True))
            self.assertEqual(json.loads(popen.call_args.kwargs["env"]["TASKLIST"]), [current])

    def test_preview_keeps_the_full_picker_list_and_excludes_english(self):
        data = self.share_preview(task(selected_fids=["cn01", "cn02"]))
        self.assertEqual(len(data["list"]), 5)
        preview = {file["fid"]: file for file in data["list"]}
        self.assertEqual(preview["cn01"]["file_name_re"], "示例.S01E01.mkv")
        self.assertFalse(preview["en01"]["file_selected"])
        self.assertNotIn("file_name_re", preview["en01"])

    def test_preview_and_transfer_share_the_unselected_starting_boundary(self):
        data = self.share_preview(task(selected_fids=["cn01", "cn02"], startfid="en01"))
        self.assertEqual([file["fid"] for file in data["list"] if "file_name_re" in file], ["cn01"])

    def test_sequence_preview_counts_only_selected_files(self):
        data = self.share_preview(task(selected_fids=["cn01", "cn02"], replace="{II}.{TASKNAME}.{EPISODE}.{EXT}"))
        self.assertEqual([file["file_name_re"] for file in data["list"] if "file_name_re" in file],
                         ["01.示例.E01.mkv", "02.示例.E02.mkv"])

    def test_removed_ids_are_reported_without_full_selection_fallback(self):
        data = self.share_preview(task(selected_fids=["removed"]))
        self.assertEqual(data["selected_missing_fids"], ["removed"])
        self.assertFalse(any("file_name_re" in file for file in data["list"]))


if __name__ == "__main__":
    unittest.main()
