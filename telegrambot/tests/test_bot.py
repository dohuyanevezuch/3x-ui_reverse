"""Offline behavioral tests. No Telegram or production API connections are made."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

try:
    from telegrambot import bot
except ImportError:
    bot = None


class FakeTelegram:
    def __init__(self):
        self.messages = []
        self.answers = []
        self.deleted = []
        self.documents = []
        self.files = {"edit-file": "new\n" + "line\n" * 1500}

    def send_message(self, chat_id, text, reply_markup=None):
        message = {
            "message_id": len(self.messages) + 1,
            "chat_id": chat_id,
            "text": text,
            "reply_markup": reply_markup,
        }
        self.messages.append(message)
        return message

    def answer_callback(self, query_id, text=""):
        self.answers.append((query_id, text))

    def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    def send_document(self, chat_id, content, filename="edit.txt"):
        self.documents.append((chat_id, content, filename))

    def download_document(self, file_id):
        return self.files[file_id]


class FakeControl:
    def __init__(self):
        self.calls = []
        self.next_session = {
            "id": "s1",
            "state": "running",
            "dialog": None,
            "output": "",
        }
        self.current = dict(self.next_session)
        self.policy = {
            "scope": "global",
            "target": "",
            "policy": None,
            "resolved": {"preset": "blocked-both", "services": ["bank"]},
            "source": {"scope": "global", "target": ""},
        }
        self.failure = None

    def request(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if self.failure:
            raise self.failure
        if method == "POST" and path == "api/sessions":
            self.current = dict(self.next_session)
            return dict(self.current)
        if method == "DELETE" and path.startswith("api/sessions/"):
            return {"id": "s1", "state": "cancelled", "dialog": None, "output": ""}
        if method == "GET" and path.startswith("api/sessions/"):
            return dict(self.current)
        if method == "POST" and path.endswith("/answer"):
            self.current = {
                "id": "s1",
                "state": "running",
                "dialog": None,
                "output": "",
            }
            return dict(self.current)
        if path.startswith("api/policies"):
            return dict(self.policy)
        if path == "api/overview":
            return {"users": 2, "groups": 1, "inbounds": 3}
        if path == "api/catalog":
            return {"presets": [{"id": "all-vpn", "label": "All"}]}
        raise AssertionError((method, path, payload))


def message(text, user=7, chat=7, kind="private", reply=None, update=1):
    result = {
        "update_id": update,
        "message": {
            "message_id": update,
            "text": text,
            "from": {"id": user},
            "chat": {"id": chat, "type": kind},
        },
    }
    if reply is not None:
        result["message"]["reply_to_message"] = {"message_id": reply}
    return result


def callback(data, user=7, chat=7, kind="private", update=2):
    return {
        "update_id": update,
        "callback_query": {
            "id": str(update),
            "data": data,
            "from": {"id": user},
            "message": {"message_id": 1, "chat": {"id": chat, "type": kind}},
        },
    }


def buttons(telegram):
    return [
        button
        for row in telegram.messages[-1]["reply_markup"]["inline_keyboard"]
        for button in row
    ]


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(bot, "Telegram controller has not been implemented")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = bot.StateStore(Path(self.tmp.name) / "state.json")
        self.telegram = FakeTelegram()
        self.control = FakeControl()
        self.now = 100.0
        self.controller = bot.Controller(
            self.telegram, self.control, {7, 8}, self.state, clock=lambda: self.now
        )

    def open_dialog(self, dialog):
        self.control.next_session["dialog"] = {"id": "d1", **dialog}
        self.controller.handle_update(message("/users"))

    def answer_payloads(self):
        return [
            payload
            for method, path, payload in self.control.calls
            if method == "POST" and path.endswith("/answer")
        ]

    def test_allowlist_and_private_chat_are_both_required(self):
        for update in [
            message("/users", user=99),
            message("/users", kind="group"),
            message("/overview", user=99),
            message("/catalog", kind="supergroup"),
        ]:
            self.controller.handle_update(update)
        self.assertEqual(self.control.calls, [])
        self.assertEqual(self.telegram.messages, [])

    def test_section_menu_has_every_bridge_section_without_shell_execution(self):
        self.controller.handle_update(message("/menu"))
        labels = {item["text"] for item in buttons(self.telegram)}
        self.assertGreaterEqual(len(labels), 18)
        self.controller.handle_update(message("/section users;reboot"))
        self.assertEqual(self.control.calls, [])

    def test_menu_maps_flat_ids_and_strips_bash_markup_as_plain_text(self):
        self.open_dialog(
            {
                "cmd": "menu",
                "title": "{red}<admin>{/}",
                "text": "Choose",
                "items": ["#head", "Heading", "user-1", "{bold}One{/}"],
            }
        )
        self.assertIn("<admin>", self.telegram.messages[-1]["text"])
        self.assertNotIn("{red}", self.telegram.messages[-1]["text"])
        items = buttons(self.telegram)
        self.assertNotIn("Heading", [item["text"] for item in items])
        self.controller.handle_update(callback(items[0]["callback_data"]))
        self.assertEqual(
            self.answer_payloads(), [{"dialog_id": "d1", "rc": 0, "value": "user-1"}]
        )

    def test_callback_rejects_different_user_chat_group_and_replay(self):
        self.open_dialog({"cmd": "menu", "items": ["one", "One"]})
        data = buttons(self.telegram)[0]["callback_data"]
        for update in [
            callback(data, user=8),
            callback(data, chat=8),
            callback(data, kind="group"),
            callback(data, user=99),
        ]:
            self.controller.handle_update(update)
        self.assertEqual(self.answer_payloads(), [])
        self.controller.handle_update(callback(data))
        self.controller.handle_update(callback(data, update=3))
        self.assertEqual(len(self.answer_payloads()), 1)

    def test_callback_checks_latest_server_dialog_before_mutation(self):
        self.open_dialog({"cmd": "menu", "items": ["one", "One"]})
        data = buttons(self.telegram)[0]["callback_data"]
        self.control.current["dialog"] = {"id": "d2", "cmd": "msg", "text": "Changed"}
        self.controller.handle_update(callback(data))
        self.assertEqual(self.answer_payloads(), [])
        self.assertIn("устарела", self.telegram.answers[-1][1])

    def test_checklist_toggle_then_submit_uses_newline_separated_tags(self):
        self.open_dialog({"cmd": "check", "items": ["a", "A", "ON", "b", "B", "OFF"]})
        self.controller.handle_update(
            callback(buttons(self.telegram)[1]["callback_data"])
        )
        done = next(item for item in buttons(self.telegram) if item["text"] == "Готово")
        self.controller.handle_update(callback(done["callback_data"], update=3))
        self.assertEqual(
            self.answer_payloads(), [{"dialog_id": "d1", "rc": 0, "value": "a\nb"}]
        )

    def test_radio_selects_one_tag_and_yesno_no_has_rc_one(self):
        self.open_dialog({"cmd": "radio", "items": ["a", "A", "ON", "b", "B", "OFF"]})
        self.controller.handle_update(
            callback(buttons(self.telegram)[1]["callback_data"])
        )
        self.assertEqual(
            self.answer_payloads()[-1], {"dialog_id": "d1", "rc": 0, "value": "b"}
        )
        self.controller.handle_update(message("/cancel"))
        self.open_dialog({"cmd": "yesno", "yes": "Да", "no": "Нет", "defaultno": True})
        self.controller.handle_update(
            callback(buttons(self.telegram)[1]["callback_data"])
        )
        self.assertEqual(
            self.answer_payloads()[-1], {"dialog_id": "d1", "rc": 1, "value": ""}
        )

    def test_input_requires_reply_to_current_prompt_and_preserves_text(self):
        self.open_dialog({"cmd": "input", "text": "Name", "default": "old"})
        prompt = self.telegram.messages[-1]["message_id"]
        self.controller.handle_update(message("new", reply=prompt + 10))
        self.controller.handle_update(message("unbound"))
        self.assertEqual(self.answer_payloads(), [])
        self.controller.handle_update(message("new\nmultiline <x>", reply=prompt))
        self.assertEqual(self.answer_payloads()[-1]["value"], "new\nmultiline <x>")

    def test_reply_with_absolute_path_is_input_rather_than_a_command(self):
        self.open_dialog({"cmd": "input", "text": "Path"})
        prompt = self.telegram.messages[-1]["message_id"]
        self.controller.handle_update(message("/etc/xray/config.json", reply=prompt))
        self.assertEqual(
            self.answer_payloads(),
            [{"dialog_id": "d1", "rc": 0, "value": "/etc/xray/config.json"}],
        )

    def test_large_edit_uses_utf8_document_and_upload_requires_current_reply(self):
        original = "line\n" * 1500
        self.open_dialog({"cmd": "edit", "text": "Edit", "default": original})
        self.assertEqual(
            self.telegram.documents, [(7, original.encode("utf-8"), "edit.txt")]
        )
        prompt = self.telegram.messages[-1]["message_id"]
        upload = message("", reply=prompt)
        del upload["message"]["text"]
        upload["message"]["document"] = {"file_id": "edit-file", "file_size": 7510}
        bad = json.loads(json.dumps(upload))
        bad["message"]["reply_to_message"]["message_id"] = prompt + 5
        self.controller.handle_update(bad)
        self.assertEqual(self.answer_payloads(), [])
        self.controller.handle_update(upload)
        self.assertEqual(self.answer_payloads()[-1]["value"], "new\n" + "line\n" * 1500)

    def test_paginated_checklist_preserves_selections_across_pages(self):
        items = [item for n in range(25) for item in (str(n), f"Item {n}", "OFF")]
        self.open_dialog({"cmd": "check", "items": items})
        self.controller.handle_update(
            callback(buttons(self.telegram)[0]["callback_data"])
        )
        next_page = next(item for item in buttons(self.telegram) if item["text"] == "→")
        self.controller.handle_update(callback(next_page["callback_data"]))
        self.controller.handle_update(
            callback(buttons(self.telegram)[4]["callback_data"])
        )
        done = next(item for item in buttons(self.telegram) if item["text"] == "Готово")
        self.controller.handle_update(callback(done["callback_data"]))
        self.assertEqual(self.answer_payloads()[-1]["value"], "0\n24")

    def test_password_default_is_not_rendered_and_input_is_deleted(self):
        self.open_dialog(
            {
                "cmd": "input",
                "text": "Password",
                "password": True,
                "default": "top-secret",
            }
        )
        prompt = self.telegram.messages[-1]["message_id"]
        self.assertNotIn("top-secret", json.dumps(self.telegram.messages))
        self.controller.handle_update(message("new-secret", reply=prompt, update=11))
        self.assertEqual(self.telegram.deleted, [(7, 11)])
        self.assertEqual(self.answer_payloads()[-1]["value"], "new-secret")

    def test_password_reply_is_deleted_even_if_control_api_rejects_it(self):
        self.open_dialog({"cmd": "input", "password": True})
        prompt = self.telegram.messages[-1]["message_id"]
        original = self.control.request

        def reject_answer(method, path, payload=None):
            if path.endswith("/answer"):
                raise bot.APIError(500, "failed")
            return original(method, path, payload)

        self.control.request = reject_answer
        self.controller.handle_update(message("secret", reply=prompt, update=17))
        self.assertEqual(self.telegram.deleted, [(7, 17)])

    def test_session_timeout_is_terminal_and_releases_local_ownership(self):
        self.controller.handle_update(message("/users"))
        self.control.current["state"] = "timed_out"
        self.controller.tick()
        self.assertEqual(self.state.sessions, {})
        self.assertIn("timed_out", self.telegram.messages[-1]["text"])

    def test_failed_dialog_delivery_is_retried_without_restarting_operation(self):
        real_send = self.telegram.send_message
        failed = False

        def flaky_send(chat, text, reply_markup=None):
            nonlocal failed
            if reply_markup and not failed:
                failed = True
                raise bot.APIError(429, "rate limited")
            return real_send(chat, text, reply_markup)

        self.telegram.send_message = flaky_send
        self.open_dialog({"cmd": "input", "text": "Name"})
        self.controller.tick()
        self.assertIsNotNone(self.telegram.messages[-1]["reply_markup"])
        prompt = self.telegram.messages[-1]["message_id"]
        self.controller.handle_update(message("Alice", reply=prompt))
        self.assertEqual(self.answer_payloads()[-1]["value"], "Alice")
        self.assertEqual(
            len([c for c in self.control.calls if c[:2] == ("POST", "api/sessions")]), 1
        )

    def test_failed_completion_delivery_does_not_discard_result(self):
        self.controller.handle_update(message("/users"))
        self.control.current["state"] = "completed"
        self.control.current["output"] = "Result"
        real_send = self.telegram.send_message
        failed = False

        def flaky_send(chat, text, reply_markup=None):
            nonlocal failed
            if "Result" in text and not failed:
                failed = True
                raise bot.APIError(429, "rate limited")
            return real_send(chat, text, reply_markup)

        self.telegram.send_message = flaky_send
        self.controller.tick()
        self.controller.tick()
        self.assertIn("Result", self.telegram.messages[-1]["text"])
        self.assertEqual(self.state.sessions, {})

    def test_large_reports_arrive_as_a_document_with_action_buttons(self):
        report = "Detailed line\n" * 1500
        self.open_dialog({"cmd": "text", "text": report})
        self.assertEqual(len(self.telegram.documents), 1)
        self.assertEqual(self.telegram.documents[0][1], report.encode("utf-8"))
        self.controller.handle_update(
            callback(buttons(self.telegram)[0]["callback_data"])
        )
        self.assertEqual(self.answer_payloads()[-1]["rc"], 0)

    def test_text_edit_preserves_multiline_and_regular_text_acknowledges(self):
        self.open_dialog({"cmd": "edit", "text": "Edit file", "default": "a\nb"})
        prompt = self.telegram.messages[-1]["message_id"]
        self.controller.handle_update(message("a\nc", reply=prompt))
        self.assertEqual(self.answer_payloads()[-1]["value"], "a\nc")
        self.controller.handle_update(message("/cancel"))
        self.open_dialog(
            {"cmd": "text", "text": "Report", "copy": [["URL", "https://local/link"]]}
        )
        self.assertIn("https://local/link", self.telegram.messages[-1]["text"])
        self.controller.handle_update(
            callback(buttons(self.telegram)[0]["callback_data"])
        )
        self.assertEqual(self.answer_payloads()[-1]["rc"], 0)

    def test_gauge_and_splash_are_progress_not_answered(self):
        self.open_dialog(
            {
                "cmd": "gauge",
                "title": "Install",
                "pct": 50,
                "phases": ["Download"],
                "states": ["done"],
            }
        )
        self.assertIn("50%", self.telegram.messages[-1]["text"])
        count = len(self.telegram.messages)
        self.controller.tick()
        self.assertEqual(len(self.telegram.messages), count)
        self.control.current["dialog"] = {
            "id": "d2",
            "cmd": "splash",
            "text": "Please wait",
            "status": "Busy",
        }
        self.controller.tick()
        self.assertIn("Busy", self.telegram.messages[-1]["text"])
        self.assertEqual(self.answer_payloads(), [])

    def test_delayed_job_reports_progress_and_completion_output_once(self):
        self.controller.handle_update(message("/users"))
        initial = len(self.telegram.messages)
        self.now += 31
        self.controller.tick()
        self.assertGreater(len(self.telegram.messages), initial)
        self.control.current = {
            "id": "s1",
            "state": "completed",
            "dialog": None,
            "output": "{green}Done{/}",
        }
        self.controller.tick()
        last = len(self.telegram.messages)
        self.controller.tick()
        self.assertEqual(len(self.telegram.messages), last)
        self.assertIn("Done", self.telegram.messages[-1]["text"])
        self.assertEqual(self.state.sessions, {})

    def test_job_lock_and_cancel_do_not_affect_another_admin(self):
        self.control.failure = bot.APIError(409, "locked")
        self.controller.handle_update(message("/users"))
        self.assertIn("занят", self.telegram.messages[-1]["text"])
        self.control.failure = None
        self.controller.handle_update(message("/users"))
        self.controller.handle_update(message("/cancel", user=8, chat=8))
        self.assertFalse(any(method == "DELETE" for method, _, _ in self.control.calls))
        self.controller.handle_update(message("/cancel"))
        self.assertIn(("DELETE", "api/sessions/s1", None), self.control.calls)
        self.assertEqual(self.state.sessions, {})

    def test_restored_session_is_rendered_for_its_original_owner(self):
        self.controller.handle_update(message("/users"))
        reloaded = bot.StateStore(self.state.path)
        restored = bot.Controller(
            self.telegram, self.control, {7}, reloaded, clock=lambda: self.now
        )
        self.control.current["dialog"] = {"id": "d2", "cmd": "msg", "text": "Resumed"}
        restored.tick()
        self.assertEqual(self.telegram.messages[-1]["chat_id"], 7)
        self.assertIn("Resumed", self.telegram.messages[-1]["text"])

    def test_native_preset_preserves_fields_and_requires_two_all_vpn_confirmations(
        self,
    ):
        self.controller.handle_update(message("/preset all-vpn user alice"))
        self.assertFalse(any(method == "PUT" for method, _, _ in self.control.calls))
        yes = buttons(self.telegram)[0]["callback_data"]
        self.controller.handle_update(callback(yes))
        prompt = self.telegram.messages[-1]["message_id"]
        self.controller.handle_update(message("yes", reply=prompt))
        self.assertFalse(any(method == "PUT" for method, _, _ in self.control.calls))
        self.controller.handle_update(message("ВЕСЬ ТРАФИК", reply=prompt))
        writes = [
            (path, payload)
            for method, path, payload in self.control.calls
            if method == "PUT"
        ]
        self.assertEqual(
            writes,
            [
                (
                    "api/policies?scope=user&target=alice",
                    {
                        "preset": "all-vpn",
                        "services": ["bank"],
                        "confirm_all": True,
                        "confirm_phrase": "ВЕСЬ ТРАФИК",
                    },
                )
            ],
        )
        self.controller.handle_update(callback(yes, update=5))
        self.assertEqual(len([c for c in self.control.calls if c[0] == "PUT"]), 1)

    def test_native_policy_scope_validation_and_reset(self):
        self.controller.handle_update(message("/policy group staff"))
        self.controller.handle_update(message("/preset blocked-ru"))
        self.assertIn(
            (
                "PUT",
                "api/policies?scope=group&target=staff",
                {"preset": "blocked-ru", "services": ["bank"]},
            ),
            self.control.calls,
        )
        self.controller.handle_update(message("/inherit"))
        self.assertIn(
            ("DELETE", "api/policies?scope=group&target=staff", None),
            self.control.calls,
        )
        count = len(self.control.calls)
        self.controller.handle_update(message("/policy user"))
        self.assertEqual(len(self.control.calls), count)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(bot, "Telegram persistence has not been implemented")

    def test_offset_saved_after_handler_and_restart_skips_processed_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = bot.StateStore(Path(tmp) / "state.json")

            class Handler:
                def __init__(self):
                    self.calls = []

                def handle_update(self, update):
                    self.calls.append((update["update_id"], state.offset))

            handler = Handler()
            poller = bot.Poller(None, handler, state)
            poller.handle_batch([message("/users", update=15)])
            self.assertEqual(handler.calls, [(15, 0)])
            reloaded = bot.StateStore(state.path)
            self.assertEqual(reloaded.offset, 16)
            bot.Poller(None, handler, reloaded).handle_batch(
                [message("/users", update=15)]
            )
            self.assertEqual(len(handler.calls), 1)

    def test_interrupted_update_is_not_reexecuted_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = bot.StateStore(Path(tmp) / "state.json")
            state.begin_update(20)
            reloaded = bot.StateStore(state.path)
            self.assertEqual(reloaded.offset, 21)
            self.assertIsNone(reloaded.processing)

    def test_corrupt_state_fails_closed_instead_of_replaying_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(ValueError):
                bot.StateStore(path)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(bot, "Telegram transports have not been implemented")

    def test_config_rejects_public_machine_endpoint_and_non_numeric_admins(self):
        env = {
            "TELEGRAM_BOT_TOKEN": "123:example",
            "TELEGRAM_ADMIN_IDS": "7,8",
            "XR_CONTROL_URL": "http://127.0.0.1:8080/secret/",
            "XR_CONTROL_TOKEN": "machine",
        }
        self.assertEqual(bot.Config.from_env(env).admin_ids, frozenset({7, 8}))
        for key, value in [
            ("XR_CONTROL_URL", "https://example.com/secret/"),
            ("XR_CONTROL_URL", "http://127.0.0.1/"),
            ("TELEGRAM_ADMIN_IDS", "7,admin"),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                bot.Config.from_env({**env, key: value})

    def test_control_transport_bearer_json_and_path_are_correct(self):
        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        captured = []

        def open_request(request, timeout):
            captured.append(request)
            return Response(b'{"id":"s1"}')

        client = bot.ControlClient(
            "http://127.0.0.1:8080/secret/", "machine", opener=open_request
        )
        self.assertEqual(
            client.request("POST", "api/sessions", {"section": "users"}), {"id": "s1"}
        )
        request = captured[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8080/secret/api/sessions")
        self.assertEqual(request.get_header("Authorization"), "Bearer machine")
        self.assertEqual(json.loads(request.data), {"section": "users"})
        with self.assertRaises(ValueError):
            client.request("GET", "http://evil.test/")

    def test_transport_errors_never_include_token_or_request_url(self):
        def fail(request, timeout):
            raise HTTPError(
                request.full_url, 500, "machine", {}, io.BytesIO(b"private machine")
            )

        client = bot.ControlClient(
            "http://127.0.0.1:8080/secret/", "machine", opener=fail
        )
        with self.assertRaises(bot.APIError) as raised:
            client.request("GET", "api/overview")
        self.assertEqual(raised.exception.status, 500)
        self.assertNotIn("machine", str(raised.exception))
        self.assertNotIn("secret", str(raised.exception))

    def test_telegram_text_has_no_parse_mode_and_splits_long_output(self):
        calls = []

        def transport(method, payload):
            calls.append((method, payload))
            return {"message_id": len(calls)}

        telegram = bot.TelegramClient("123:example", transport=transport)
        telegram.send_message(7, "<script>" + "я" * 5000)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(len(payload["text"]) <= 4000 for _, payload in calls))
        self.assertTrue(all("parse_mode" not in payload for _, payload in calls))
        self.assertEqual(
            "".join(payload["text"] for _, payload in calls), "<script>" + "я" * 5000
        )

    def test_emoji_output_respects_telegram_utf16_length_limit(self):
        calls = []
        telegram = bot.TelegramClient(
            "123:example",
            transport=lambda method, payload: calls.append(payload)
            or {"message_id": len(calls)},
        )
        telegram.send_message(7, "🙂" * 3000)
        self.assertEqual(len(calls), 2)
        self.assertTrue(
            all(len(item["text"].encode("utf-16-le")) // 2 <= 4000 for item in calls)
        )

    def test_markup_stripping_preserves_configuration_placeholders(self):
        self.assertEqual(
            bot.plain("{red}Warning{/} {UPSTREAM_IP} {host}"),
            "Warning {UPSTREAM_IP} {host}",
        )

    def test_document_download_rejects_remote_paths_and_non_utf8_content(self):
        telegram = bot.TelegramClient(
            "123:example", transport=lambda method, payload: {"file_path": "../secret"}
        )
        with self.assertRaises(bot.APIError):
            telegram.download_document("f1")
        telegram.transport = lambda method, payload: {
            "file_path": "documents/file.txt",
            "file_size": 2,
        }
        telegram.opener = lambda request, timeout: io.BytesIO(b"\xff\xfe")
        with self.assertRaises(bot.APIError) as raised:
            telegram.download_document("f1")
        self.assertEqual(raised.exception.status, 415)

    def test_document_upload_preserves_exact_utf8_bytes(self):
        captured = []
        telegram = bot.TelegramClient("123:example")
        telegram.opener = lambda request, timeout: captured.append(
            request
        ) or io.BytesIO(b'{"ok":true,"result":{"message_id":1}}')
        telegram.send_document(7, b"{host}\r\nline\n", "edit.txt")
        self.assertIn(b"\r\n\r\n{host}\r\nline\n\r\n--", captured[0].data)
        self.assertNotIn(
            b'name="protect_content"',
            captured[0].data,
            "Edit documents must allow the administrator to save and edit them",
        )
        self.assertEqual(
            captured[0].full_url, "https://api.telegram.org/bot123:example/sendDocument"
        )


if __name__ == "__main__":
    unittest.main()
