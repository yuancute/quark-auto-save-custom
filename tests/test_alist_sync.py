import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch


plugin_path = Path(os.environ.get("ALIST_PLUGIN_PATH", Path(__file__).with_name("alist_sync.py")))
spec = importlib.util.spec_from_file_location("alist_sync_under_test", plugin_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
AlistSync = module.Alist_sync


class Response:
    def __init__(self, body, status=200):
        self.body = body
        self.status_code = status

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body

    def raise_for_status(self):
        if self.status_code != 200:
            raise module.requests.exceptions.HTTPError("mock HTTP error")


def success(content):
    return Response({"code": 200, "message": "success", "data": {"content": content}})


def raw_plugin():
    plugin = object.__new__(AlistSync)
    plugin.url = "http://mock.invalid"
    plugin.token = "mock"
    plugin.quark_storage_id = 6
    plugin.save_storage_id = 5
    plugin.tv_mode = 0
    return plugin


class AlistSyncTests(unittest.TestCase):
    source_files = [{"name": "one.mp4", "is_dir": False}, {"name": "two.mkv", "is_dir": False}]

    def fixture(self, *, verify="", full=False, save="/shows/title",
                destination="/local/shows/title", verification="/local/shows/title",
                check=None, target=None, source=None):
        plugin = raw_plugin()
        task = {
            "taskname": "title", "savepath": "/NAS/title",
            "addition": {"alist_sync": {"enable": True, "save_path": save,
                                         "verify_path": verify, "full_path_mode": full}},
        }
        plugin.get_storage_path = lambda storage_id: (
            {"driver": "Quark", "mount_path": "/quark", "addition": '{"root_folder_id":"0","other":""}'}
            if storage_id == 6 else {"driver": "Local", "mount_path": "/local"}
        )
        calls = []
        copies = []

        def send(method, url, **kwargs):
            self.assertEqual(method, "POST")
            self.assertEqual(url, "http://mock.invalid/api/fs/list")
            payload = json.loads(kwargs["data"])
            path = payload["path"]
            calls.append(payload)
            if "force_root" in payload:
                self.assertEqual(path, destination)
                return check if check is not None else success([])
            if path == "/quark/NAS/title":
                return source if source is not None else success(self.source_files)
            self.assertEqual(path, verification)
            return target if target is not None else success([])

        plugin._send_request = send
        plugin.save_start = lambda names: copies.append(list(names))
        return plugin, task, calls, copies

    def run_plugin(self, plugin, task):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            plugin.run(task)
        return output.getvalue()

    def test_business_error_with_null_data_skips_copy(self):
        plugin, task, _, copies = self.fixture(target=Response({
            "code": 500, "message": "object not found", "data": None,
        }))
        output = self.run_plugin(plugin, task)
        self.assertEqual(copies, [])
        self.assertIn("code=500", output)
        self.assertIn("跳过本次同步", output)

    def test_non_json_target_skips_copy(self):
        plugin, task, _, copies = self.fixture(target=Response(ValueError("not JSON")))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [])

    def test_valid_empty_target_copies_source(self):
        plugin, task, _, copies = self.fixture(target=success([]))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [["one.mp4", "two.mkv"]])

    def test_successful_null_content_is_empty_directory(self):
        plugin, task, _, copies = self.fixture(target=success(None))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [["one.mp4", "two.mkv"]])

    def test_only_missing_files_are_copied(self):
        plugin, task, _, copies = self.fixture(target=success([self.source_files[0]]))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [["two.mkv"]])

    def test_all_existing_files_skip_copy(self):
        plugin, task, _, copies = self.fixture(target=success(self.source_files))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [])
        self.assertEqual(plugin.verify_path, "/local/shows/title")

    def test_relative_verification_uses_its_own_path(self):
        plugin, task, _, copies = self.fixture(verify="/library/title/", verification="/local/library/title")
        self.run_plugin(plugin, task)
        self.assertEqual(plugin.verify_path, "/local/library/title")
        self.assertEqual(copies, [["one.mp4", "two.mkv"]])

    def test_full_verification_uses_its_own_path(self):
        plugin, task, _, copies = self.fixture(verify="library/title/", full=True,
            save="/elsewhere/title", destination="/elsewhere/title", verification="/library/title")
        self.run_plugin(plugin, task)
        self.assertEqual(plugin.verify_path, "/library/title")
        self.assertEqual(copies, [["one.mp4", "two.mkv"]])

    def test_root_full_verification_remains_root(self):
        plugin, task, _, _ = self.fixture(verify="/", full=True,
            save="/elsewhere/title", destination="/elsewhere/title", verification="/")
        self.run_plugin(plugin, task)
        self.assertEqual(plugin.verify_path, "/")

    def test_default_save_path_has_no_duplicate_slashes(self):
        plugin, task, _, _ = self.fixture(save="", destination="/local/NAS/title", verification="/local/NAS/title")
        self.run_plugin(plugin, task)
        self.assertEqual(plugin.save_path, "/local/NAS/title")

    def test_confirmed_missing_destination_preserves_first_sync(self):
        missing = Response({"code": 500, "message": "failed get obj: object not found", "data": None})
        plugin, task, calls, copies = self.fixture(check=missing)
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [["one.mp4", "two.mkv"]])
        self.assertEqual(len(calls), 2)

    def test_destination_permission_error_is_not_missing(self):
        denied = Response({"code": 403, "message": "permission denied", "data": None})
        plugin, task, calls, copies = self.fixture(check=denied)
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [])
        self.assertEqual(len(calls), 1)

    def test_destination_http_error_is_not_missing(self):
        plugin, task, calls, copies = self.fixture(check=Response({}, status=503))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [])
        self.assertEqual(len(calls), 1)

    def test_new_destination_still_checks_custom_verification(self):
        missing = Response({"code": 500, "message": "object not found", "data": None})
        plugin, task, _, copies = self.fixture(check=missing, target=missing,
            verify="/library/title", verification="/local/library/title")
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [])

    def test_source_failure_skips_copy(self):
        plugin, task, _, copies = self.fixture(source=Response({"code": 500, "message": "offline", "data": None}))
        self.run_plugin(plugin, task)
        self.assertEqual(copies, [])

    def test_storage_failure_skips_without_exception(self):
        for failed_id in (6, 5):
            with self.subTest(storage_id=failed_id):
                plugin, task, _, copies = self.fixture()
                original = plugin.get_storage_path
                plugin.get_storage_path = lambda storage_id: None if storage_id == failed_id else original(storage_id)
                self.run_plugin(plugin, task)
                self.assertEqual(copies, [])

    def test_invalid_directory_responses_return_failure(self):
        responses = [
            Response({}, status=500), Response(ValueError("not JSON")), Response([]), Response({}),
            Response({"code": 200, "data": None}), Response({"code": 200, "data": {}}),
            success({}), success([None]), success([{"name": "one.mp4"}]),
            success([{"name": 1, "is_dir": False}]),
            Response({"code": 500, "message": "object not found", "data": None}),
        ]
        for response in responses:
            with self.subTest(response=response.body):
                plugin = raw_plugin()
                plugin._send_request = lambda *args, **kwargs: response
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertIsNone(plugin.get_path_list("/local/title"))

    def test_request_timeout_is_set(self):
        plugin = raw_plugin()
        with patch.object(module.requests, "request", return_value=success([])) as request:
            plugin._send_request("POST", "http://mock.invalid/api/fs/list", data="{}")
        self.assertEqual(request.call_args.kwargs["timeout"], 30)

    def test_bad_user_response_fails_safely(self):
        plugin = raw_plugin()
        with patch.object(module.requests, "request", return_value=Response({"code": 200, "data": None})):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(plugin.verify_server())

    def test_bad_storage_response_fails_safely(self):
        plugin = raw_plugin()
        with patch.object(module.requests, "request", return_value=Response({"code": 200, "data": None})):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(plugin.get_storage_path(6))

    def test_reverse_episodes_sync_in_ascending_order_with_subtitles_after_video(self):
        reversed_source = [
            {"name": "剧名.S01E20.mp4", "is_dir": False},
            {"name": "剧名.S01E10.mp4", "is_dir": False},
            {"name": "剧名.S01E02.mp4", "is_dir": False},
            {"name": "剧名.S01E01.zh.ass", "is_dir": False},
            {"name": "剧名.S01E01.mp4", "is_dir": False},
            {"name": "剧名.S00E01.mp4", "is_dir": False},
        ]
        plugin, task, _, copies = self.fixture(source=success(reversed_source))
        self.run_plugin(plugin, task)
        self.assertEqual(
            copies,
            [[
                "剧名.S01E01.mp4",
                "剧名.S01E01.zh.ass",
                "剧名.S01E02.mp4",
                "剧名.S01E10.mp4",
                "剧名.S01E20.mp4",
                "剧名.S00E01.mp4",
            ]],
        )

    def test_raw_numbered_files_sync_in_natural_numeric_order(self):
        reversed_source = [
            {"name": "第20集.mp4", "is_dir": False},
            {"name": "第10集.mp4", "is_dir": False},
            {"name": "第2集.mp4", "is_dir": False},
            {"name": "第1集.mp4", "is_dir": False},
        ]
        plugin, task, _, copies = self.fixture(source=success(reversed_source))
        self.run_plugin(plugin, task)
        self.assertEqual(
            copies,
            [["第1集.mp4", "第2集.mp4", "第10集.mp4", "第20集.mp4"]],
        )

    def test_multi_season_subdirs_sync_ascending_with_specials_last(self):
        plugin = raw_plugin()
        plugin.get_storage_path = lambda storage_id: (
            {"driver": "Quark", "mount_path": "/quark", "addition": '{"root_folder_id":"0"}'}
            if storage_id == 6 else {"driver": "Local", "mount_path": "/local"}
        )
        fs = {
            "/quark/NAS/剧名": [
                {"name": "Season 02", "is_dir": True},
                {"name": "Season 10", "is_dir": True},
                {"name": "Season 00", "is_dir": True},
                {"name": "Specials", "is_dir": True},
                {"name": "Season 01", "is_dir": True},
            ],
            "/quark/NAS/剧名/Season 01": [
                {"name": "剧名.S01E02.mp4", "is_dir": False},
                {"name": "剧名.S01E01.mp4", "is_dir": False},
            ],
            "/quark/NAS/剧名/Season 02": [
                {"name": "剧名.S02E02.mp4", "is_dir": False},
                {"name": "剧名.S02E01.mp4", "is_dir": False},
            ],
            "/quark/NAS/剧名/Season 10": [
                {"name": "剧名.S10E01.mp4", "is_dir": False},
            ],
            "/quark/NAS/剧名/Season 00": [
                {"name": "剧名.S00E01.mp4", "is_dir": False},
            ],
            "/quark/NAS/剧名/Specials": [
                {"name": "SP01.mp4", "is_dir": False},
            ],
            "/local/电视剧/剧名": [],
        }
        copies = []

        def fake_send(method, url, **kwargs):
            payload = json.loads(kwargs["data"])
            if url.endswith("/api/fs/mkdir"):
                fs.setdefault(payload["path"], [])
                return Response({"code": 200, "message": "success", "data": None})
            if url.endswith("/api/fs/copy"):
                copies.append((payload["src_dir"], list(payload["names"])))
                return Response({"code": 200, "message": "success", "data": None})
            if url.endswith("/api/fs/list"):
                path = payload["path"]
                if path not in fs:
                    return Response({"code": 500, "message": "object not found", "data": None})
                return success(fs[path])
            raise AssertionError(f"Unexpected URL {url}")

        plugin._send_request = fake_send
        task = {
            "taskname": "剧名",
            "savepath": "/NAS/剧名",
            "addition": {"alist_sync": {"enable": True, "save_path": "/电视剧/剧名", "verify_path": "", "full_path_mode": False}},
        }
        self.run_plugin(plugin, task)
        self.assertEqual(
            copies,
            [
                ("/quark/NAS/剧名/Season 01", ["剧名.S01E01.mp4", "剧名.S01E02.mp4"]),
                ("/quark/NAS/剧名/Season 02", ["剧名.S02E01.mp4", "剧名.S02E02.mp4"]),
                ("/quark/NAS/剧名/Season 10", ["剧名.S10E01.mp4"]),
                ("/quark/NAS/剧名/Season 00", ["剧名.S00E01.mp4"]),
                ("/quark/NAS/剧名/Specials", ["SP01.mp4"]),
            ],
        )


if __name__ == "__main__":
    unittest.main()
