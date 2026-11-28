import importlib.util
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path


class RemoteBridgeTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "bridge", Path(__file__).parents[1] / "controlplane/xrserver/bridge.py"
        )
        self.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bridge)

    def test_answer_is_bound_to_the_current_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.bridge.atomic_json(
                path / "response.json", {"id": "old", "rc": 0, "value": "wrong"}
            )

            def answer():
                for _ in range(100):
                    if (path / "request.json").exists():
                        request = json.loads(
                            (path / "request.json").read_text(encoding="utf-8")
                        )
                        self.bridge.atomic_json(
                            path / "response.json",
                            {"id": request["id"], "rc": 0, "value": "ok"},
                        )
                        return
                    time.sleep(0.01)

            worker = threading.Thread(target=answer)
            worker.start()
            result = self.bridge.exchange(
                path, {"cmd": "input", "title": "Имя"}, timeout=2
            )
            worker.join()
            self.assertEqual(result, (0, "ok"))

    def test_file_contents_are_inlined_and_progress_does_not_wait(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertEqual(
                self.bridge.exchange(path, {"cmd": "gauge", "pct": 45}), (0, "")
            )
            self.assertEqual(json.loads((path / "request.json").read_text())["pct"], 45)
            text = path / "text.txt"
            text.write_text("параметры", encoding="utf-8")
            request = self.bridge.prepare_request({"cmd": "text", "file": str(text)})
            self.assertEqual(request["text"], "параметры")
            self.assertNotIn("file", request)

    def test_timeout_cancels_without_an_implicit_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                self.bridge.exchange(Path(tmp), {"cmd": "yesno"}, timeout=0.02), (1, "")
            )

    def test_reconfigured_endpoint_leaves_nested_menus_without_confirming_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "restart-web").touch()
            self.assertEqual(self.bridge.exchange(path, {"cmd": "yesno"}), (1, ""))
            self.assertEqual(self.bridge.exchange(path, {"cmd": "menu"}), (1, ""))
            self.assertEqual(
                self.bridge.exchange(
                    path, {"cmd": "text", "text": "Параметры сохранены"}
                ),
                (0, ""),
            )


if __name__ == "__main__":
    unittest.main()
