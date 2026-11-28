"""Stdlib-only Telegram client. Operations execute exclusively through the API.

Run from the repository root with ``python3 -m telegrambot``. Importing this
module performs no network calls, loads no credentials and starts no threads.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

LOG = logging.getLogger("xr-telegram")
SECTIONS = {
    "manager": "Главное меню",
    "users": "Пользователи",
    "groups": "Группы",
    "inbounds": "Inbound-ы",
    "routing": "Маршрутизация",
    "web": "Web / TLS",
    "nodes": "Ноды",
    "settings": "Настройки",
    "service": "Службы",
    "version": "Версия / обновление",
    "remove": "Удаление",
    "diag": "Диагностика",
    "pdf": "PDF-инструкция",
    "info": "Информация",
    "status": "Статус",
    "docker": "Docker",
    "bbr": "BBR",
}
PRESETS = {"blocked-ru", "blocked-both", "essentials", "all-vpn", "custom"}
TERMINAL = {
    "completed",
    "done",
    "failed",
    "cancelled",
    "canceled",
    "error",
    "exited",
    "timed_out",
}
PASSIVE = {"gauge", "splash", "ping", "suspend", "resume", "quit"}
MARKUP = re.compile(
    r"\{(?:/|green|red|yellow|orange|accent|cyan|blue|magenta|dim|bold|white|track)\}|\x1b\[[0-?]*[ -/]*[@-~]"
)
PAGE_SIZE = 20
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_INPUT_CHARS = 1024 * 1024
HELP = (
    "Управление 3x-ui\n"
    "/menu — все операции установщика\n"
    "/section ИМЯ — открыть раздел (например users, routing, web, docker)\n"
    "/overview — сводка API; /catalog — каталог\n"
    "/policy [global | group ИМЯ | user ИМЯ] — политика и выбор области\n"
    "/preset ИМЯ [ОБЛАСТЬ ЦЕЛЬ] — blocked-ru, blocked-both, essentials, all-vpn, custom\n"
    "/inherit [ОБЛАСТЬ ЦЕЛЬ] — удалить переопределение\n"
    "/cancel — остановить свою операцию / подтверждение\n"
    "Значения ввода отправляйте ответом на конкретное сообщение бота. "
    "Команды разделов: " + ", ".join("/" + name for name in SECTIONS)
)


def plain(value: Any) -> str:
    """Remove installer color tags; Telegram messages deliberately use no parser."""
    return MARKUP.sub("", str(value if value is not None else ""))


def validate_control_url(value: str) -> str:
    parsed = urlsplit(value)
    try:
        loopback = ipaddress.ip_address(parsed.hostname or "").is_loopback
        _ = parsed.port
    except ValueError:
        loopback = False
    if (
        parsed.scheme != "http"
        or not loopback
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not parsed.path.strip("/")
        or ".." in parsed.path.split("/")
        or "%" in parsed.path
        or "\\" in parsed.path
    ):
        raise ValueError(
            "XR_CONTROL_URL must be an HTTP loopback URL with the secret base path"
        )
    return value.rstrip("/") + "/"


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: frozenset[int]
    control_url: str
    control_token: str
    state_path: Path

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        required = (
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_ADMIN_IDS",
            "XR_CONTROL_URL",
            "XR_CONTROL_TOKEN",
        )
        if any(not env.get(key, "").strip() for key in required):
            raise ValueError(
                "Set TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_IDS, XR_CONTROL_URL and XR_CONTROL_TOKEN"
            )
        raw_ids = [part.strip() for part in env["TELEGRAM_ADMIN_IDS"].split(",")]
        if not all(re.fullmatch(r"[1-9][0-9]*", part) for part in raw_ids):
            raise ValueError(
                "TELEGRAM_ADMIN_IDS must contain positive numeric user IDs separated by commas"
            )
        token = env["TELEGRAM_BOT_TOKEN"].strip()
        machine = env["XR_CONTROL_TOKEN"].strip()
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or any(
            c.isspace() for c in machine
        ):
            raise ValueError("Invalid bot token or machine token format")
        return cls(
            token,
            frozenset(map(int, raw_ids)),
            validate_control_url(env["XR_CONTROL_URL"].strip()),
            machine,
            Path(
                env.get(
                    "TELEGRAM_STATE_FILE", "/var/lib/xr-control/telegram-state.json"
                )
            ),
        )


class APIError(Exception):
    """Safe error text: never include URLs, headers or upstream response bodies."""

    def __init__(self, status: int, message: str = "Request failed"):
        self.status = status
        super().__init__(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(opener: Callable, request: Request, timeout: float) -> Any:
    try:
        with opener(request, timeout=timeout) as response:
            body = response.read(8 * 1024 * 1024 + 1)
            if len(body) > 8 * 1024 * 1024:
                raise APIError(502, "Response too large")
            return json.loads(body)
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise APIError(status, f"HTTP {status}") from None
    except (URLError, TimeoutError, OSError):
        raise APIError(0, "Connection failed") from None
    except (ValueError, UnicodeError):
        raise APIError(502, "Invalid JSON response") from None


class ControlClient:
    def __init__(self, base_url: str, token: str, opener: Callable | None = None):
        self.base_url = validate_control_url(base_url)
        self.token = token
        # No environment proxy and no redirect can receive the machine credential.
        self.opener = opener or build_opener(ProxyHandler({}), NoRedirect()).open

    def request(self, method: str, path: str, payload: dict | None = None) -> Any:
        parsed = urlsplit(path)
        if (
            not path.startswith("api/")
            or parsed.scheme
            or parsed.netloc
            or parsed.fragment
            or ".." in parsed.path.split("/")
            or "\\" in path
        ):
            raise ValueError("API request must remain below the configured base path")
        data = (
            None
            if payload is None
            else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        return http_json(self.opener, request, 15)


class TelegramClient:
    def __init__(self, token: str, transport: Callable | None = None):
        self.base_url = "https://api.telegram.org/bot" + token + "/"
        self.opener = build_opener(NoRedirect()).open
        self.transport = transport or self._request

    def _request(self, method: str, payload: dict) -> Any:
        request = Request(
            self.base_url + method,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        result = http_json(self.opener, request, float(payload.get("timeout", 0)) + 20)
        if not isinstance(result, dict) or not result.get("ok"):
            raise APIError(
                int(result.get("error_code", 502)) if isinstance(result, dict) else 502,
                "Telegram request failed",
            )
        return result.get("result")

    def get_updates(self, offset: int, timeout: int = 20) -> list[dict]:
        return self.transport(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": ["message", "callback_query"],
            },
        )

    def send_message(
        self, chat_id: int, text: str, reply_markup: dict | None = None
    ) -> dict:
        # Plain text avoids interpreting either HTML or Markdown supplied by users/API.
        text = str(text) or "(пусто)"
        result = {}
        chunks, chunk, units = [], [], 0
        for char in text:
            size = 2 if ord(char) > 0xFFFF else 1
            if units + size > 4000:
                chunks.append("".join(chunk))
                chunk, units = [], 0
            chunk.append(char)
            units += size
        chunks.append("".join(chunk))
        for index, chunk in enumerate(chunks):
            payload = {
                "chat_id": chat_id,
                "text": chunk,
                "link_preview_options": {"is_disabled": True},
            }
            if reply_markup is not None and index == len(chunks) - 1:
                payload["reply_markup"] = reply_markup
            result = self.transport("sendMessage", payload)
        return result

    def answer_callback(self, query_id: str, text: str = ""):
        return self.transport(
            "answerCallbackQuery", {"callback_query_id": query_id, "text": text[:180]}
        )

    def delete_message(self, chat_id: int, message_id: int):
        return self.transport(
            "deleteMessage", {"chat_id": chat_id, "message_id": message_id}
        )

    def send_document(self, chat_id: int, content: bytes, filename: str = "edit.txt"):
        # Files remain in memory; neither received names nor contents reach the shell/filesystem.
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]+", filename)
            or len(content) > MAX_DOCUMENT_BYTES
        ):
            raise ValueError("Invalid document name or size")
        boundary = "xr" + secrets.token_hex(18)
        prefix = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{filename}"\r\n'
            "Content-Type: text/plain; charset=utf-8\r\n\r\n"
        ).encode("utf-8")
        request = Request(
            self.base_url + "sendDocument",
            method="POST",
            data=prefix + content + f"\r\n--{boundary}--\r\n".encode("ascii"),
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
        result = http_json(self.opener, request, 30)
        if not isinstance(result, dict) or not result.get("ok"):
            raise APIError(502, "Telegram document upload failed")
        return result.get("result")

    def download_document(self, file_id: str) -> str:
        result = self.transport("getFile", {"file_id": file_id})
        path = result.get("file_path", "")
        if (
            not re.fullmatch(r"[A-Za-z0-9_./-]+", path)
            or path.startswith("/")
            or any(part in (".", "..") for part in path.split("/"))
            or result.get("file_size", 0) > MAX_DOCUMENT_BYTES
        ):
            raise APIError(413, "Invalid document path or size")
        url = self.base_url.replace("/bot", "/file/bot", 1) + path
        try:
            with self.opener(Request(url), timeout=30) as response:
                content = response.read(MAX_DOCUMENT_BYTES + 1)
            if len(content) > MAX_DOCUMENT_BYTES:
                raise APIError(413, "Document too large")
            return content.decode("utf-8")
        except HTTPError as exc:
            status = exc.code
            exc.close()
            raise APIError(status, "Document download failed") from None
        except (URLError, TimeoutError, OSError):
            raise APIError(0, "Document download failed") from None
        except UnicodeError:
            raise APIError(415, "Document must be UTF-8 text") from None


class StateStore:
    """Atomic durable offsets and active session ownership; never stores input values.

    A receipt is recorded before processing a Telegram update. If the process dies
    during an operation, that uncertain update is skipped at restart, never replayed.
    The completed offset is recorded only after handling. This chooses at-most-once
    execution over retrying a potentially destructive command after a crash.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.offset = 0
        self.processing: int | None = None
        self.sessions: dict[str, str] = {}
        if self.path.exists():
            try:
                value = json.loads(self.path.read_text(encoding="utf-8"))
                self.offset = value["offset"]
                self.processing = value.get("processing")
                self.sessions = value.get("sessions", {})
                if (
                    type(self.offset) is not int
                    or self.offset < 0
                    or (
                        self.processing is not None
                        and (type(self.processing) is not int or self.processing < 0)
                    )
                    or not isinstance(self.sessions, dict)
                    or any(
                        not re.fullmatch(r"-?[0-9]+:[1-9][0-9]*", key)
                        or not isinstance(sid, str)
                        or not sid
                        for key, sid in self.sessions.items()
                    )
                ):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise ValueError(
                    "Invalid Telegram state; refusing to replay stored updates"
                ) from None
            if self.processing is not None:
                self.offset = max(self.offset, self.processing + 1)
                self.processing = None
                self.save()

    def save(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + "." + secrets.token_hex(6) + ".tmp")
        try:
            with tmp.open("x", encoding="utf-8") as stream:
                os.chmod(tmp, 0o600)
                json.dump(
                    {
                        "offset": self.offset,
                        "processing": self.processing,
                        "sessions": self.sessions,
                    },
                    stream,
                    ensure_ascii=False,
                )
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.path)
            if os.name == "posix":
                descriptor = os.open(
                    self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                )
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
        finally:
            tmp.unlink(missing_ok=True)

    def begin_update(self, update_id: int):
        self.processing = update_id
        self.save()

    def finish_update(self, update_id: int):
        self.offset = max(self.offset, update_id + 1)
        self.processing = None
        self.save()


@dataclass
class Session:
    id: str
    dialog: dict | None = None
    selected: set[str] = field(default_factory=set)
    page: int = 0
    prompt_id: int | None = None
    last_progress: float = 0.0
    progress_kind: str = ""
    error_reported: bool = False
    needs_render: bool = False


@dataclass
class Action:
    owner: tuple[int, int]
    session: str | None
    dialog: str
    kind: str
    value: Any = None


@dataclass
class PresetConfirmation:
    dialog: str
    path: str
    payload: dict
    prompt_id: int | None = None


class Controller:
    def __init__(
        self,
        telegram: TelegramClient,
        control: ControlClient,
        admin_ids: set[int],
        state: StateStore,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.telegram, self.control, self.admin_ids = (
            telegram,
            control,
            frozenset(admin_ids),
        )
        self.state, self.clock = state, clock
        self.sessions: dict[tuple[int, int], Session] = {}
        self.callbacks: dict[str, Action] = {}
        self.views: dict[tuple[int, int], str] = {}
        self.contexts: dict[tuple[int, int], tuple[str, str]] = {}
        self.confirmations: dict[tuple[int, int], PresetConfirmation] = {}
        for key, session_id in self.state.sessions.items():
            chat, user = map(int, key.split(":"))
            if user in self.admin_ids:
                self.sessions[(chat, user)] = Session(
                    session_id, last_progress=self.clock()
                )

    def _owner(self, user: dict, chat: dict) -> tuple[int, int] | None:
        user_id, chat_id = user.get("id"), chat.get("id")
        if (
            type(user_id) is int
            and user_id in self.admin_ids
            and type(chat_id) is int
            and chat.get("type") == "private"
        ):
            return chat_id, user_id
        return None

    def _invalidate(self, owner: tuple[int, int]):
        self.callbacks = {
            key: value for key, value in self.callbacks.items() if value.owner != owner
        }

    def _button(
        self,
        owner: tuple[int, int],
        dialog: str,
        label: str,
        kind: str,
        value: Any = None,
        session: str | None = None,
    ) -> dict:
        token = "xr:" + secrets.token_urlsafe(12)
        self.callbacks[token] = Action(owner, session, dialog, kind, value)
        return {
            "text": plain(label).replace("\t", " · ")[:90] or "(пусто)",
            "callback_data": token,
        }

    def _send(self, owner, text, rows=None):
        markup = {"inline_keyboard": rows} if rows is not None else None
        text = plain(text)
        if len(text) > 12000:
            self.telegram.send_document(owner[0], text.encode("utf-8"), "report.txt")
            text = "Длинный текст приложен как report.txt."
        return self.telegram.send_message(owner[0], text, markup)

    def _error(self, owner, exc: APIError):
        if exc.status == 409:
            text = "Сервер занят другой операцией или диалог уже изменился. Дождитесь завершения и повторите команду."
        elif exc.status in (401, 403):
            text = "API отклонил доступ. Проверьте машинный токен и loopback-настройки службы."
        elif exc.status == 404:
            text = "Сессия или ресурс больше не существует. Откройте раздел заново."
        else:
            text = f"Ошибка API ({exc.status or 'соединение'}). Проверьте состояние службы; команда автоматически не повторяется."
        self._send(owner, text)

    def handle_update(self, update: dict):
        query = update.get("callback_query")
        if isinstance(query, dict):
            self._handle_callback(query)
            return
        msg = update.get("message")
        if not isinstance(msg, dict):
            return
        owner = self._owner(msg.get("from") or {}, msg.get("chat") or {})
        if owner is None:
            return
        try:
            text = msg.get("text")
            if isinstance(msg.get("document"), dict):
                self._document(owner, msg)
                return
            if not isinstance(text, str):
                return
            # A replied absolute path such as /etc/xray is data. /cancel remains available.
            replied_input = self._is_current_input(owner, msg)
            if text.startswith("/") and (
                not replied_input or text.strip().split("@", 1)[0] == "/cancel"
            ):
                self._command(owner, text)
            else:
                self._input(owner, msg, text)
        except APIError as exc:
            self._error(owner, exc)

    def _command(self, owner, text: str):
        pieces = text.split()
        command = pieces[0].split("@", 1)[0].lower()
        args = pieces[1:]
        if command in ("/start", "/menu"):
            if owner in self.sessions:
                self._send(
                    owner,
                    "Операция уже выполняется. Ответьте на текущий диалог или используйте /cancel.",
                )
                return
            self._invalidate(owner)
            self.confirmations.pop(owner, None)
            dialog = secrets.token_hex(8)
            self.views[owner] = dialog
            rows = [
                [self._button(owner, dialog, label, "section", section)]
                for section, label in SECTIONS.items()
            ]
            rows.append([self._button(owner, dialog, "Сводка API", "overview")])
            self._send(
                owner,
                "3x-ui — выберите раздел. /help — команды и персональные политики.",
                rows,
            )
        elif command == "/help":
            self._send(owner, HELP)
        elif command == "/cancel":
            self._cancel(owner)
        elif command in ("/overview", "/catalog"):
            path = "api/overview" if command == "/overview" else "api/catalog"
            self._send(
                owner,
                json.dumps(
                    self.control.request("GET", path), ensure_ascii=False, indent=2
                ),
            )
        elif command == "/section":
            if len(args) != 1 or args[0] not in SECTIONS:
                self._send(owner, "Допустимые разделы: " + ", ".join(SECTIONS))
            else:
                self._start(owner, args[0])
        elif command[1:] in SECTIONS:
            self._start(owner, command[1:])
        elif command in ("/policy", "/preset", "/inherit"):
            if owner in self.sessions:
                self._send(
                    owner, "Сначала завершите текущую операцию или используйте /cancel."
                )
                return
            self._native(owner, command, args)
        else:
            self._send(owner, "Неизвестная команда. /help — список команд.")

    def _start(self, owner, section: str):
        if owner in self.sessions:
            self._send(owner, "Операция уже выполняется. /cancel — остановить её.")
            return
        self._invalidate(owner)
        self.confirmations.pop(owner, None)
        value = self.control.request("POST", "api/sessions", {"section": section})
        sid = str(value["id"])
        self.sessions[owner] = Session(sid, last_progress=self.clock())
        self.state.sessions[f"{owner[0]}:{owner[1]}"] = sid
        self.state.save()
        if not value.get("dialog"):
            self._send(owner, "Операция запущена. Ожидаю диалог… /cancel — остановить.")
        self._consume(owner, value)

    def _forget(self, owner):
        self.sessions.pop(owner, None)
        self._invalidate(owner)
        self.state.sessions.pop(f"{owner[0]}:{owner[1]}", None)
        self.state.save()

    def _cancel(self, owner):
        session = self.sessions.get(owner)
        if session:
            self.control.request("DELETE", "api/sessions/" + quote(session.id, safe=""))
            self._forget(owner)
        self.confirmations.pop(owner, None)
        self._invalidate(owner)
        self._send(
            owner,
            (
                "Операция отменена."
                if session
                else "Текущее подтверждение отменено. Активной сессии нет."
            ),
        )

    def tick(self):
        for owner, session in list(self.sessions.items()):
            try:
                value = self.control.request(
                    "GET", "api/sessions/" + quote(session.id, safe="")
                )
                session.error_reported = False
                self._consume(owner, value)
            except APIError as exc:
                if not session.error_reported:
                    self._error(owner, exc)
                    session.error_reported = True
                if exc.status in (404, 410):
                    self._forget(owner)

    def _consume(self, owner, value):
        session = self.sessions.get(owner)
        if not session:
            return
        if value.get("state") in TERMINAL:
            output = plain(value.get("output") or "")
            status = value.get("state")
            self._send(
                owner,
                f"Операция завершена: {status}." + ("\n" + output if output else ""),
            )
            self._forget(owner)
            return
        dialog = value.get("dialog")
        now = self.clock()
        if isinstance(dialog, dict) and dialog.get("id"):
            changed = not session.dialog or session.dialog.get("id") != dialog["id"]
            if changed:
                old_kind = session.progress_kind
                session.dialog, session.page, session.prompt_id = dict(dialog), 0, None
                session.selected = {tag for tag, _, on in self._items(dialog) if on}
                self._invalidate(owner)
                kind = dialog.get("cmd")
                if (
                    kind not in PASSIVE
                    or kind != old_kind
                    or now - session.last_progress >= 5
                ):
                    self._render(owner)
            elif session.needs_render:
                self._render(owner)
        elif session.dialog is not None:
            session.dialog, session.prompt_id = None, None
            self._invalidate(owner)
        if (
            not dialog or dialog.get("cmd") in PASSIVE
        ) and now - session.last_progress >= 30:
            self._send(owner, "Операция ещё выполняется… /cancel — остановить.")
            session.last_progress = now

    @staticmethod
    def _items(dialog) -> list[tuple[str, str, bool]]:
        raw = dialog.get("items") or []
        stride = 3 if dialog.get("cmd") in ("check", "radio") else 2
        return [
            (
                str(raw[i]),
                plain(raw[i + 1]),
                stride == 3 and str(raw[i + 2]).upper() == "ON",
            )
            for i in range(0, len(raw) - stride + 1, stride)
        ]

    def _render(self, owner):
        session = self.sessions[owner]
        session.needs_render = True
        dialog = session.dialog or {}
        did, kind = str(dialog.get("id", "")), dialog.get("cmd")
        self._invalidate(owner)
        text = "\n\n".join(
            plain(dialog.get(field)) for field in ("title", "text") if dialog.get(field)
        )
        rows = []
        button = lambda label, action, value=None: self._button(
            owner, did, label, action, value, session.id
        )
        if kind in ("menu", "check", "radio"):
            items = self._items(dialog)
            headings = [
                plain(tag[1:] or label)
                for tag, label, _ in items
                if tag.startswith("#")
            ]
            if headings:
                text += "\n" + " · ".join(headings)
            items = [item for item in items if not item[0].startswith("#")]
            pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
            session.page = max(0, min(session.page, pages - 1))
            for tag, label, on in items[
                session.page * PAGE_SIZE : (session.page + 1) * PAGE_SIZE
            ]:
                prefix = (
                    ("☑ " if tag in session.selected else "☐ ")
                    if kind == "check"
                    else ("● " if on else "○ ") if kind == "radio" else ""
                )
                rows.append(
                    [
                        button(
                            prefix + label,
                            "toggle" if kind == "check" else "select",
                            tag,
                        )
                    ]
                )
            navigation = []
            if session.page > 0:
                navigation.append(button("←", "page", session.page - 1))
            if session.page + 1 < pages:
                navigation.append(button("→", "page", session.page + 1))
            if navigation:
                rows.append(navigation)
                text += f"\nСтраница {session.page + 1}/{pages}"
            if kind == "check":
                rows.append([button("Готово", "done")])
            rows.append([button(dialog.get("cancel") or "Назад", "back")])
        elif kind == "yesno":
            rows = [
                [
                    button(dialog.get("yes") or "Да", "yes"),
                    button(dialog.get("no") or "Нет", "back"),
                ]
            ]
            text += "\nПо умолчанию: " + plain(
                dialog.get("no") or "Нет"
                if dialog.get("defaultno", True)
                else dialog.get("yes") or "Да"
            )
        elif kind in ("input", "edit"):
            text += "\nОтветьте на это сообщение текстом. Для пустого значения нажмите «Пусто»."
            if dialog.get("password"):
                text += "\nВвод пароля: сообщение будет удалено после отправки API."
            elif dialog.get("default"):
                default = str(dialog["default"])
                if kind == "edit" and len(default) > 3500:
                    self.telegram.send_document(owner[0], default.encode("utf-8"))
                    text += "\nТекущее содержимое приложено как edit.txt."
                else:
                    text += "\nТекущее значение:\n" + default
            if kind == "edit":
                text += "\nДля большого файла отправьте UTF-8 .txt документ ответом на это сообщение (до 2 МиБ; до 1 Ми символов)."
            rows = [
                [button("По умолчанию", "default"), button("Пусто", "empty")],
                [button("Назад", "back")],
            ]
        elif kind in ("msg", "text"):
            for copy_item in dialog.get("copy") or []:
                if isinstance(copy_item, (list, tuple)) and len(copy_item) == 2:
                    text += "\n" + plain(copy_item[0]) + ": " + plain(copy_item[1])
            rows = [[button(dialog.get("ok") or "Продолжить", "yes")]]
        elif kind == "gauge":
            states = dialog.get("states") or []
            for index, phase in enumerate(dialog.get("phases") or []):
                state = states[index] if index < len(states) else "pending"
                text += (
                    "\n"
                    + {"done": "✓", "failed": "✗", "current": "⏳"}.get(state, "·")
                    + " "
                    + plain(phase)
                )
            try:
                pct = max(0, min(100, int(dialog.get("pct") or 0)))
            except (TypeError, ValueError):
                pct = 0
            text += f"\n{pct}% — выполняется… /cancel"
        elif kind == "splash":
            text += "\n" + plain(dialog.get("status") or "Загрузка…")
        elif kind in PASSIVE:
            session.needs_render = False
            return
        else:
            text += (
                "\nЭтот вид диалога не поддерживается. /cancel — остановить операцию."
            )
        result = self._send(owner, text or "Выберите действие", rows if rows else None)
        if kind in ("input", "edit"):
            session.prompt_id = result["message_id"]
        if kind in PASSIVE:
            session.progress_kind, session.last_progress = kind, self.clock()
        session.needs_render = False

    def _fresh(self, owner, session_id: str, dialog_id: str) -> bool:
        session = self.sessions.get(owner)
        if (
            not session
            or session.id != session_id
            or not session.dialog
            or str(session.dialog.get("id")) != dialog_id
        ):
            return False
        value = self.control.request(
            "GET", "api/sessions/" + quote(session_id, safe="")
        )
        current = value.get("dialog") or {}
        if value.get("state") in TERMINAL or str(current.get("id", "")) != dialog_id:
            self._consume(owner, value)
            return False
        return True

    def _answer(self, owner, rc=0, value=""):
        session = self.sessions[owner]
        did = str((session.dialog or {})["id"])
        result = self.control.request(
            "POST",
            "api/sessions/" + quote(session.id, safe="") + "/answer",
            {"dialog_id": did, "rc": rc, "value": value},
        )
        self._invalidate(owner)
        session.dialog, session.prompt_id = None, None
        if isinstance(result, dict) and result.get("id"):
            self._consume(owner, result)

    def _handle_callback(self, query: dict):
        owner = self._owner(
            query.get("from") or {}, (query.get("message") or {}).get("chat") or {}
        )
        action = self.callbacks.get(query.get("data", ""))
        if owner is None or not action or action.owner != owner:
            self.telegram.answer_callback(
                query["id"], "Кнопка недоступна или устарела."
            )
            return
        try:
            if action.session is not None:
                if not self._fresh(owner, action.session, action.dialog):
                    self.telegram.answer_callback(query["id"], "Кнопка устарела.")
                    return
            elif self.views.get(owner) != action.dialog:
                self.telegram.answer_callback(query["id"], "Кнопка устарела.")
                return
            self.telegram.answer_callback(query["id"])
            if action.kind == "section":
                self._start(owner, action.value)
            elif action.kind == "overview":
                self._send(
                    owner,
                    json.dumps(
                        self.control.request("GET", "api/overview"),
                        ensure_ascii=False,
                        indent=2,
                    ),
                )
            elif action.kind == "confirm_preset":
                self._confirm_preset(owner)
            elif action.kind == "cancel_preset":
                self._cancel(owner)
            elif action.kind == "toggle":
                session = self.sessions[owner]
                if action.value in session.selected:
                    session.selected.remove(action.value)
                else:
                    session.selected.add(action.value)
                self._render(owner)
            elif action.kind == "page":
                self.sessions[owner].page = action.value
                self._render(owner)
            elif action.kind == "done":
                session = self.sessions[owner]
                chosen = [
                    tag
                    for tag, _, _ in self._items(session.dialog)
                    if tag in session.selected and not tag.startswith("#")
                ]
                self._answer(owner, value="\n".join(chosen))
            elif action.kind == "select":
                self._answer(owner, value=action.value)
            elif action.kind == "back":
                self._answer(owner, rc=1)
            elif action.kind == "yes":
                self._answer(owner)
            elif action.kind == "empty":
                self._answer(owner, value="")
            elif action.kind == "default":
                self._answer(
                    owner,
                    value=str((self.sessions[owner].dialog or {}).get("default") or ""),
                )
        except APIError as exc:
            self._error(owner, exc)

    def _is_current_input(self, owner, msg: dict) -> bool:
        reply = (msg.get("reply_to_message") or {}).get("message_id")
        confirmation = self.confirmations.get(owner)
        session = self.sessions.get(owner)
        return reply is not None and bool(
            (confirmation and confirmation.prompt_id == reply)
            or (session and session.prompt_id == reply)
        )

    def _document(self, owner, msg: dict):
        session = self.sessions.get(owner)
        if (
            not self._is_current_input(owner, msg)
            or not session
            or not session.dialog
            or session.dialog.get("cmd") != "edit"
        ):
            self._send(
                owner,
                "Документ принимается только ответом на текущий запрос редактирования.",
            )
            return
        document = msg["document"]
        if document.get("file_size", 0) > MAX_DOCUMENT_BYTES:
            self._send(
                owner, "Файл превышает 2 МиБ. Отправьте меньший UTF-8 текстовый файл."
            )
            return
        if not self._fresh(owner, session.id, str(session.dialog["id"])):
            self._send(owner, "Диалог изменился. Ответьте на новый запрос.")
            return
        text = self.telegram.download_document(document["file_id"])
        self._input(owner, msg, text)

    def _input(self, owner, msg: dict, text: str):
        if len(text) > MAX_INPUT_CHARS:
            self._send(owner, "Текст превышает ограничение API: 1 Ми символов.")
            return
        reply = (msg.get("reply_to_message") or {}).get("message_id")
        confirmation = self.confirmations.get(owner)
        if (
            confirmation
            and confirmation.prompt_id is not None
            and reply == confirmation.prompt_id
        ):
            if text != "ВЕСЬ ТРАФИК":
                self._send(
                    owner,
                    "Подтверждение не совпало. Введите ВЕСЬ ТРАФИК ответом на запрос или /cancel.",
                )
                return
            payload = {
                **confirmation.payload,
                "confirm_all": True,
                "confirm_phrase": text,
            }
            # Invalidate before mutation: an uncertain network result must not be retried by a stale reply.
            self.confirmations.pop(owner, None)
            self._invalidate(owner)
            self.control.request("PUT", confirmation.path, payload)
            self._send(owner, "Пресет all-vpn сохранён.")
            return
        session = self.sessions.get(owner)
        if (
            not session
            or session.prompt_id is None
            or session.prompt_id != reply
            or not session.dialog
            or session.dialog.get("cmd") not in ("input", "edit")
        ):
            self._send(
                owner,
                "Ответьте на текущее сообщение ввода. /menu — разделы, /cancel — отмена.",
            )
            return
        if not self._fresh(owner, session.id, str(session.dialog["id"])):
            self._send(owner, "Диалог изменился. Ответьте на новый запрос.")
            return
        password = session.dialog.get("password")
        try:
            self._answer(owner, value=text)
        finally:
            if password:
                try:
                    self.telegram.delete_message(owner[0], msg["message_id"])
                except APIError:
                    self._send(
                        owner,
                        "Не удалось удалить сообщение с паролем. Удалите его в чате вручную.",
                    )

    def _scope(self, owner, args: list[str]) -> tuple[str, str]:
        if not args:
            return self.contexts.get(owner, ("global", ""))
        if args == ["global"]:
            return "global", ""
        if len(args) == 2 and args[0] in ("group", "user") and args[1]:
            return args[0], args[1]
        raise ValueError("Область: global | group ИМЯ | user ИМЯ")

    def _native(self, owner, command: str, args: list[str]):
        try:
            if command == "/preset":
                if not args or args[0] not in PRESETS:
                    raise ValueError("Пресеты: " + ", ".join(sorted(PRESETS)))
                preset, scope_args = args[0], args[1:]
            else:
                preset, scope_args = "", args
            scope, target = self._scope(owner, scope_args)
        except ValueError as exc:
            self._send(owner, str(exc))
            return
        self.contexts[owner] = (scope, target)
        self._invalidate(owner)
        self.confirmations.pop(owner, None)
        path = "api/policies?" + urlencode({"scope": scope, "target": target})
        if command == "/inherit":
            self.control.request("DELETE", path)
            self._send(owner, "Переопределение удалено: " + scope + " " + target)
            return
        policy = self.control.request("GET", path)
        if command == "/policy":
            self._send(owner, json.dumps(policy, ensure_ascii=False, indent=2))
            return
        payload = dict(policy.get("policy") or policy.get("resolved") or {})
        payload.pop("confirm_all", None)
        payload.pop("confirm_phrase", None)
        payload["preset"] = preset
        if preset == "all-vpn":
            dialog = secrets.token_hex(8)
            self.views[owner] = dialog
            self.confirmations[owner] = PresetConfirmation(dialog, path, payload)
            self._send(
                owner,
                "⚠ ALL-VPN: весь внешний трафик пойдёт через VPN.\nОбласть: "
                + scope
                + " "
                + target
                + "\nПодтверждение 1 из 2. Продолжить?",
                [
                    [
                        self._button(owner, dialog, "Да, продолжить", "confirm_preset"),
                        self._button(owner, dialog, "Отмена", "cancel_preset"),
                    ]
                ],
            )
        else:
            self.control.request("PUT", path, payload)
            self._send(
                owner, "Пресет сохранён: " + preset + " (" + scope + " " + target + ")"
            )

    def _confirm_preset(self, owner):
        confirmation = self.confirmations.get(owner)
        if not confirmation or confirmation.prompt_id is not None:
            return
        self._invalidate(owner)
        result = self._send(
            owner,
            "Подтверждение 2 из 2: ответьте на это сообщение точной фразой ВЕСЬ ТРАФИК. /cancel — отмена.",
        )
        confirmation.prompt_id = result["message_id"]


class Poller:
    def __init__(
        self, telegram: TelegramClient | None, controller: Controller, state: StateStore
    ):
        self.telegram, self.controller, self.state = telegram, controller, state

    def handle_batch(self, updates: list[dict]):
        for update in updates:
            update_id = update.get("update_id")
            if type(update_id) is not int or update_id < self.state.offset:
                continue
            self.state.begin_update(update_id)
            try:
                self.controller.handle_update(update)
            except Exception as exc:
                # No tracebacks: urllib exceptions can contain the Telegram bot URL.
                LOG.error(
                    "Update handling failed (%s); update will not be replayed",
                    type(exc).__name__,
                )
            self.state.finish_update(update_id)

    def run(self):
        failures = 0
        while True:
            try:
                self.controller.tick()
                updates = self.telegram.get_updates(
                    self.state.offset, 2 if self.controller.sessions else 20
                )
                self.handle_batch(updates)
                failures = 0
            except APIError as exc:
                failures += 1
                LOG.warning("Polling connection failed (status %s)", exc.status)
                time.sleep(min(30, 2 ** min(failures, 5)))


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    try:
        config = Config.from_env()
        state = StateStore(config.state_path)
        telegram = TelegramClient(config.bot_token)
        controller = Controller(
            telegram,
            ControlClient(config.control_url, config.control_token),
            config.admin_ids,
            state,
        )
        LOG.info("Starting private Telegram control client")
        Poller(telegram, controller, state).run()
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError) as exc:
        LOG.error("Cannot start Telegram bot (%s)", type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
