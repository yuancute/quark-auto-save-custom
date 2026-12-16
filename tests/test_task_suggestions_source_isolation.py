import importlib.util
import json
import os
import sys
import unittest


RUN_PATH = os.environ.get("QAS_RUN_PATH", "/app/app/run.py")
APP_ROOT = os.environ.get("QAS_APP_ROOT", "/app")

sys.path.insert(0, APP_ROOT)
sys.path.insert(0, os.path.join(APP_ROOT, "app"))

spec = importlib.util.spec_from_file_location("qas_run_under_test", RUN_PATH)
qas_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qas_run)


class EmptyErrorResponse:
    status_code = 523
    content = b""
    text = ""
    headers = {}

    def raise_for_status(self):
        raise qas_run.requests.exceptions.HTTPError("523 Server Error")

    def json(self):
        raise json.JSONDecodeError("Expecting value", "", 0)


class SuccessfulPanSou:
    def __init__(self, server):
        self.server = server

    def search(self, keyword, refresh=False):
        return [
            {
                "shareurl": "https://pan.quark.cn/s/test-link",
                "taskname": keyword,
                "content": "",
                "datetime": "2026-07-10 08:00:00",
                "channel": "test",
                "source": "PanSou",
            }
        ]


class SuccessfulPublicResponse:
    status_code = 200
    content = b"results"
    text = "results"
    headers = {"content-type": "application/json"}

    def raise_for_status(self):
        return None

    def json(self):
        return [
            {
                "shareurl": "https://pan.quark.cn/s/public-link",
                "taskname": "public result",
                "content": "",
                "datetime": "2026-07-10 09:00:00",
                "channel": "test",
                "source": "Public",
            }
        ]


class FailingPanSou:
    def __init__(self, server):
        self.server = server

    def search(self, keyword, refresh=False):
        raise RuntimeError("PanSou unavailable")


class TaskSuggestionsSourceIsolationTest(unittest.TestCase):
    def setUp(self):
        self.original_is_login = qas_run.is_login
        self.original_config_data = qas_run.config_data
        self.original_requests_get = qas_run.requests.get
        self.original_pansou = qas_run.PanSou

        qas_run.is_login = lambda: True
        qas_run.config_data = {
            "source": {
                "net": {"enable": ""},
                "cloudsaver": {"server": ""},
                "pansou": {"server": "http://pansou:8888"},
            }
        }
        qas_run.requests.get = lambda *args, **kwargs: EmptyErrorResponse()
        qas_run.PanSou = SuccessfulPanSou

    def tearDown(self):
        qas_run.is_login = self.original_is_login
        qas_run.config_data = self.original_config_data
        qas_run.requests.get = self.original_requests_get
        qas_run.PanSou = self.original_pansou

    def test_failed_public_source_does_not_hide_pansou_results(self):
        with qas_run.app.test_client() as client:
            response = client.get("/task_suggestions?q=question&d=1")

        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertNotIn("message", payload)
        self.assertEqual(1, len(payload["data"]))
        self.assertEqual("PanSou", payload["data"][0]["source"])

    def test_one_source_exception_does_not_hide_other_results(self):
        qas_run.requests.get = lambda *args, **kwargs: SuccessfulPublicResponse()
        qas_run.PanSou = FailingPanSou

        with qas_run.app.test_client() as client:
            response = client.get("/task_suggestions?q=question&d=1")

        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertNotIn("message", payload)
        self.assertEqual(1, len(payload["data"]))
        self.assertEqual("Public", payload["data"][0]["source"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
