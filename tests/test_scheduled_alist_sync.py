import ast
import contextlib
import importlib.util
import io
import json
import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call


core_path = Path(os.environ.get("QAS_MAIN_PATH", Path(__file__).with_name("quark_auto_save.py")))
plugin_path = Path(os.environ.get("ALIST_PLUGIN_PATH", Path(__file__).with_name("alist_sync.py")))
spec = importlib.util.spec_from_file_location("alist_sync_under_test", plugin_path)
plugin_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin_module)
source_tree = ast.parse(core_path.read_text())
functions = [node for node in source_tree.body if isinstance(node, ast.FunctionDef) and node.name in {"do_save", "main"}]
assert len(functions) == 2
compiled_functions = compile(ast.Module(body=functions, type_ignores=[]), str(core_path), "exec")


class FixedDate(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 11, 3, 17, 0, 0, tzinfo=tz)

    @classmethod
    def today(cls):
        return cls.now()


def task(name="title", enable=True, enddate="2099-01-15"):
    return {
        "taskname": name, "shareurl": "http://mock.invalid/share", "savepath": "/NAS/title",
        "enddate": enddate, "runweek": [1, 2, 3, 4, 5, 6, 7],
        "addition": {"alist_sync": {"enable": enable, "save_path": "/shows/title",
                                     "verify_path": "", "full_path_mode": False}},
    }


class ScheduledAlistSyncTests(unittest.TestCase):
    def setUp(self):
        self.alist = SimpleNamespace(is_active=True, run=Mock(return_value=None))
        self.other = SimpleNamespace(is_active=True, run=Mock(return_value=None))
        self.plugins = {"alist_sync": self.alist, "alist_strm_gen": self.other}
        self.account = SimpleNamespace(nickname="mock", is_active=True,
            update_savepath_fid=Mock(), do_save_task=Mock(return_value=False))
        self.config = {"cookie": "mock", "plugins": {}, "tasklist": [task()]}
        defaults = {"alist_sync": {"enable": False, "save_path": "", "verify_path": "", "full_path_mode": False}}
        self.config_adapter = SimpleNamespace(
            load_plugins=Mock(return_value=(self.plugins, {}, defaults)),
            read_json=Mock(return_value=self.config), write_json=Mock(),
            breaking_change_update=Mock(), get_cookies=Mock(return_value=["mock"]),
        )
        self.environment = {}
        self.namespace = {
            "Config": self.config_adapter, "CONFIG_DATA": self.config, "datetime": FixedDate, "json": json,
            "os": SimpleNamespace(environ=self.environment, path=SimpleNamespace(exists=lambda path: True)),
            "sys": SimpleNamespace(argv=["quark_auto_save.py", "/app/config/mock-config.json"]),
            "Quark": Mock(return_value=self.account), "verify_account": Mock(), "do_sign": Mock(), "NOTIFYS": [],
        }
        exec(compiled_functions, self.namespace)

    def run_tasks(self, tasks):
        with contextlib.redirect_stdout(io.StringIO()):
            self.namespace["do_save"](self.account, tasks)

    def run_main(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.namespace["main"]()

    def test_no_updates_runs_enabled_alist_only(self):
        current = task()
        self.run_tasks([current])
        self.alist.run.assert_called_once_with(current, account=self.account, tree=False)
        self.other.run.assert_not_called()

    def test_no_updates_with_disabled_alist_runs_no_plugins(self):
        self.run_tasks([task(enable=False)])
        self.alist.run.assert_not_called()
        self.other.run.assert_not_called()

    def test_missing_task_plugin_config_defaults_to_disabled(self):
        current = task()
        del current["addition"]
        self.run_tasks([current])
        self.assertFalse(current["addition"]["alist_sync"]["enable"])
        self.alist.run.assert_not_called()
        self.other.run.assert_not_called()

    def test_new_files_run_all_active_plugins(self):
        new_tree = object()
        self.account.do_save_task.return_value = new_tree
        current = task()
        self.run_tasks([current])
        self.alist.run.assert_called_once_with(current, account=self.account, tree=new_tree)
        self.other.run.assert_called_once_with(current, account=self.account, tree=new_tree)

    def test_failed_share_or_network_skips_all_plugins(self):
        self.account.do_save_task.return_value = None
        self.run_tasks([task()])
        self.alist.run.assert_not_called()
        self.other.run.assert_not_called()

    def test_expired_task_is_skipped(self):
        self.run_tasks([task(enddate="2026-10-13")])
        self.account.do_save_task.assert_not_called()
        self.alist.run.assert_not_called()
        self.other.run.assert_not_called()

    def test_task_outside_weekday_is_skipped(self):
        current = task()
        current["runweek"] = [1, 3, 5]
        self.run_tasks([current])
        self.account.do_save_task.assert_not_called()
        self.alist.run.assert_not_called()

    def test_inactive_alist_is_skipped(self):
        self.alist.is_active = False
        self.run_tasks([task()])
        self.alist.run.assert_not_called()
        self.other.run.assert_not_called()

    def test_mixed_tasks_only_sync_successful_active_tasks(self):
        self.account.do_save_task.side_effect = [False, object(), None]
        current = [task("no updates"), task("new files"), task("failed"), task("expired", enddate="2000-01-01")]
        self.run_tasks(current)
        self.assertEqual(self.account.do_save_task.call_count, 3)
        self.assertEqual([c.args[0]["taskname"] for c in self.alist.run.call_args_list], ["no updates", "new files"])
        self.assertEqual([c.args[0]["taskname"] for c in self.other.run.call_args_list], ["new files"])

    def test_scheduled_main_reads_saved_tasks_and_syncs_without_updates(self):
        self.assertNotIn("TASKLIST", self.environment)
        self.run_main()
        self.config_adapter.read_json.assert_called_once_with("/app/config/mock-config.json")
        self.alist.run.assert_called_once()
        self.assertIs(self.alist.run.call_args.kwargs["tree"], False)
        self.namespace["do_sign"].assert_called_once_with(self.account)
        self.other.run.assert_not_called()

    def test_manual_main_uses_requested_task_and_syncs_without_updates(self):
        self.environment["TASKLIST"] = json.dumps([task("manual task")])
        self.run_main()
        self.alist.run.assert_called_once()
        self.assertEqual(self.alist.run.call_args.args[0]["taskname"], "manual task")
        self.namespace["do_sign"].assert_not_called()
        self.other.run.assert_not_called()

    def real_alist(self, target_listing):
        plugin = object.__new__(plugin_module.Alist_sync)
        plugin.is_active = True
        plugin.quark_storage_id = 6
        plugin.save_storage_id = 5
        plugin.tv_mode = 0
        plugin.get_storage_path = lambda storage_id: (
            {"driver": "Quark", "mount_path": "/quark", "addition": '{"root_folder_id":"0","other":""}'}
            if storage_id == 6 else {"driver": "Local", "mount_path": "/local"}
        )
        plugin.get_path = Mock(return_value=True)
        plugin.get_path_list = Mock(side_effect=[
            [{"name": "present.mp4", "is_dir": False}, {"name": "missing.mkv", "is_dir": False}],
            target_listing,
        ])
        plugin.save_start = Mock()
        self.plugins["alist_sync"] = plugin
        return plugin

    def test_scheduled_no_updates_syncs_only_missing_local_files(self):
        plugin = self.real_alist([{"name": "present.mp4", "is_dir": False}])
        self.run_main()
        plugin.save_start.assert_called_once_with(["missing.mkv"])
        self.assertEqual(plugin.get_path_list.call_args_list, [call("/quark/NAS/title"), call("/local/shows/title")])
        self.other.run.assert_not_called()

    def test_scheduled_target_read_failure_does_not_copy(self):
        plugin = self.real_alist(None)
        self.run_main()
        plugin.get_path_list.assert_called()
        plugin.save_start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
