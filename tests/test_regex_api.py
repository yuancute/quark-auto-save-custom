"""Exercise the real Flask routes without initialization, network or save operations."""

import contextlib
import copy
import importlib.util
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

backend_path = Path(os.environ.get("QAS_BACKEND_PATH", Path(__file__).with_name("run.py")))
sys.path.insert(0, str(backend_path.parent.parent))
sys.path.insert(0, str(Path(__file__).parent))
spec = importlib.util.spec_from_file_location("regex_backend_under_test", backend_path)
backend = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = backend
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(backend)


class RegexApiTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for target in ("requests.sessions.Session.request", "subprocess.run"):
            self.stack.enter_context(patch(target, side_effect=AssertionError("network or subprocess execution forbidden")))
        self.stack.enter_context(patch.object(backend, "Quark", side_effect=AssertionError("Quark access forbidden")))
        self.stack.enter_context(patch.object(backend, "run_python", side_effect=AssertionError("save execution forbidden")))
        self.stack.enter_context(patch.object(backend.Config, "write_json", side_effect=AssertionError("config writes forbidden")))
        backend.config_data = {"webui": {"username": "fixture", "password": "fixture"}, "tasklist": [{"enddate": "2026-10-13"}]}
        backend.app.config["TESTING"] = True
        self.client = backend.app.test_client()
        with self.client.session_transaction() as session:
            session["token"] = backend.get_login_token()

    def post(self, endpoint="/regex_recommend", **data):
        payload = {"files": ["E29.mkv", "E28.mkv"], "taskname": "小城良方", **data}
        return self.client.post(endpoint, json=payload)

    def test_every_endpoint_requires_authentication(self):
        client = backend.app.test_client()
        for path, method in (("/regex_presets", "GET"), ("/regex_recommend", "POST"), ("/regex_preview", "POST")):
            with self.subTest(path=path):
                response = client.open(path, method=method, json={})
                self.assertEqual(response.status_code, 401)
                self.assertFalse(response.json["success"])

    def test_catalog_includes_five_core_presets_and_clean_variables(self):
        response = self.client.get("/regex_presets")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["data"]["presets"]), 5)
        self.assertIn("{EPISODE}", {item["key"] for item in response.json["data"]["variables"]})
        self.assertIn("{VARIETY_TAG}", {item["key"] for item in response.json["data"]["variables"]})

    def test_authenticated_page_renders_the_new_controls(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("自动识别重命名", page)
        self.assertIn("确认并保存运行", page)
        self.assertIn("插入替换变量", page)
        self.assertIn("按文件名识别", page)

    def test_recommendation_uses_real_filename_fixture(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        result = response.json["data"]
        self.assertEqual(result["key"], "$TV_AUTO")
        self.assertEqual(result["matched_count"], 2)
        self.assertEqual(result["preview"][0]["file_name_re"], "小城良方.S01E29.mkv")

    def test_preview_resolves_builtin_preset(self):
        response = self.post("/regex_preview", pattern="$TV_AUTO", replace="")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["data"]["preview"][0]["file_name_re"], "小城良方.S01E29.mkv")

    def test_customized_preset_is_not_replaced_by_catalog_definition(self):
        definition = {"pattern": r"^E(?P<episode>\d+)\.mkv$", "replace": "{STEM}.{EXT}"}
        payload = {"$TV_EPISODE": definition}
        original = copy.deepcopy(payload)
        response = self.post("/regex_preview", pattern="$TV_EPISODE", magic_regex=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["data"]["preview"][0]["file_name_re"], "E29.mkv")
        self.assertEqual(payload, original)

    def test_blank_replacement_preserves_original_names(self):
        response = self.post("/regex_preview", pattern="$VIDEO_FILES")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["data"]["preview"][0]["file_name_re"], "E29.mkv")

    def test_folders_are_ignored(self):
        response = self.post(files=[{"file_name": "E29.mkv", "dir": True}])
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json["data"]["key"])

    def test_bad_json_and_payload_types_return_400(self):
        for endpoint in ("/regex_recommend", "/regex_preview"):
            for payload in ([], {"files": {}}, {"files": [None]}, {"taskname": 1}, {"magic_regex": []}, {"hint": {}}, {"files": ["x" * 513]}):
                with self.subTest(endpoint=endpoint, payload_type=type(payload).__name__):
                    response = self.client.post(endpoint, json=payload)
                    self.assertEqual(response.status_code, 400)
                    self.assertFalse(response.json["success"])
            response = self.client.post(endpoint, data="{bad", content_type="application/json")
            self.assertEqual(response.status_code, 400)

    def test_invalid_regex_and_replacement_return_400(self):
        for data in ({"pattern": "["}, {"pattern": 1}, {"replace": {}}, {"pattern": ".*", "replace": r"\9"}):
            with self.subTest(data=data):
                response = self.post("/regex_preview", **data)
                self.assertEqual(response.status_code, 400)

    def test_invalid_selected_preset_definition_returns_400(self):
        for definition in (None, [], {}, {"pattern": 1}, {"pattern": ".*", "replace": []}):
            with self.subTest(definition=definition):
                response = self.post("/regex_preview", pattern="$CUSTOM", magic_regex={"$CUSTOM": definition})
                self.assertEqual(response.status_code, 400)

    def test_custom_definition_can_omit_replacement(self):
        response = self.post("/regex_preview", pattern="$CUSTOM", magic_regex={"$CUSTOM": {"pattern": r"^.*\.mkv$"}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["data"]["preview"][0]["file_name_re"], "E29.mkv")

    def test_request_definitions_do_not_leak_into_other_requests(self):
        response = self.post("/regex_preview", pattern="$CUSTOM", magic_regex={"$CUSTOM": {"pattern": ".*", "replace": "fixture"}})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("$CUSTOM", backend.MagicRename().magic_regex)
        self.assertEqual(self.post().json["data"]["key"], "$TV_AUTO")

    def test_sequence_number_preview_is_resolved(self):
        response = self.post("/regex_preview", pattern="$TV_AUTO", replace="{II}.{TASKNAME}.{EPISODE}.{EXT}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["data"]["preview"][0]["file_name_re"], "02.小城良方.E29.mkv")

    def test_quality_collision_is_reported_and_recommendation_preserves_names(self):
        files = ["Show.S01E01.1080p.mkv", "Show.S01E01.2160p.mkv"]
        response = self.post("/regex_preview", files=files, pattern="$TV_AUTO")
        self.assertTrue(response.json["data"]["collision"])
        self.assertEqual(self.post(files=files).json["data"]["key"], "$MEDIA_KEEP")

    def test_endpoints_do_not_write_existing_configuration(self):
        before = copy.deepcopy(backend.config_data)
        self.client.get("/regex_presets")
        self.post()
        self.post("/regex_preview", pattern="$TV_EPISODE")
        self.assertEqual(backend.config_data, before)


if __name__ == "__main__":
    unittest.main()
