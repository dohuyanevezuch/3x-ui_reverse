import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

REPO = Path(__file__).parents[1]
sys.path.insert(0, str(REPO / "controlplane"))
from xrserver.policies import PolicyStore


class PolicyLifecycleTests(unittest.TestCase):
    def test_existing_group_operations_preserve_and_remove_policies(self):
        script = (REPO / "3x-ui_reverse_install.sh").read_text(encoding="utf-8")
        code = script.split("<<'XRHELPER'\n", 1)[1].split("\nXRHELPER\n", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            store = PolicyStore(path / "controlplane.sqlite3")
            store.put("group", "Family", {"preset": "essentials"})
            (path / "controlplane.json").write_text("{}", encoding="utf-8")
            with patch.dict(os.environ, {"XR_STATE_DIR": directory}):
                helper = ModuleType("helper")
                exec(compile(code, "xr_helper.py", "exec"), helper.__dict__)
            panel = {"groups": {"Family"}, "users": {"alice"}}

            def call(route, body=None, **kwargs):
                if route == "/clients/groups/rename":
                    panel["groups"].remove(body["oldName"])
                    panel["groups"].add(body["newName"])
                elif route == "/clients/groups/delete":
                    panel["groups"].remove(body["name"])
                elif route == "/clients/groups/create":
                    panel["groups"].add(body["name"])
                elif route == "/clients/del/alice":
                    panel["users"].remove("alice")
                elif route == "/clients/list":
                    return {"success": True, "obj": [{"email": "alice"}]}
                else:
                    raise AssertionError(route)
                return {"success": True, "obj": None}

            helper.call = call
            helper.cmd_group_rename(["Family", "Friends"])
            self.assertEqual(panel["groups"], {"Friends"})
            self.assertEqual(
                store.resolve(group="Friends")["resolved"]["preset"], "essentials"
            )
            self.assertIsNone(store.stored("group", "Family"))
            helper.cmd_group_delete(["Friends"])
            helper.cmd_group_create(["Friends"])
            self.assertIsNone(store.stored("group", "Friends"))
            store.put("user", "alice", {"preset": "essentials"})
            helper.cmd_del_user(["alice"])
            self.assertFalse(panel["users"])
            self.assertIsNone(store.stored("user", "alice"))


if __name__ == "__main__":
    unittest.main()
