import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

SECTIONS = {
    "manager",
    "users",
    "groups",
    "inbounds",
    "routing",
    "web",
    "nodes",
    "settings",
    "service",
    "version",
    "remove",
    "diag",
    "pdf",
    "info",
    "status",
    "docker",
    "bbr",
    "control",
}
INTERACTIVE = {
    "menu",
    "input",
    "password",
    "yesno",
    "check",
    "radio",
    "checklist",
    "radiolist",
    "text",
    "msg",
    "edit",
    "textbox",
    "message",
}
LOG = logging.getLogger("xrserver")


class SessionManager:
    def __init__(self, config, restart_scheduler=None, telegram_stopper=None):
        self.config = config
        self.root = Path(config.state_dir) / "control-sessions"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.sessions = {}
        self.active_id = None
        self.restart_scheduler = restart_scheduler or self._schedule_restart
        self.telegram_stopper = telegram_stopper or self._schedule_telegram_stop

    def _schedule_systemd(self, sid, action, unit):
        subprocess.run(
            [
                "systemd-run",
                "--unit=3xr-" + action + "-" + sid,
                "--on-active=3s",
                "/bin/systemctl",
                *(
                    ["try-restart", unit]
                    if action == "restart"
                    else ["disable", "--now", unit]
                ),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            check=True,
            timeout=10,
        )

    def _schedule_restart(self, sid):
        self._schedule_systemd(sid, "restart", "3x-ui-reverse-web")

    def _schedule_telegram_stop(self, sid):
        self._schedule_systemd(sid, "stop", "3x-ui-reverse-telegram")

    def start(self, section, owner):
        if section not in SECTIONS:
            raise ValueError("Неизвестный раздел")
        with self.lock:
            if self.active_id:
                raise RuntimeError("Другая операция уже выполняется")
            # Bound retained completed operations and remove their private dialogs.
            for sid, item in list(self.sessions.items()):
                if item["state"] != "running" and (
                    time.monotonic() - item["created"] > 3600
                    or len(self.sessions) >= 100
                ):
                    shutil.rmtree(item["directory"], ignore_errors=True)
                    self.sessions.pop(sid, None)
            sid = secrets.token_urlsafe(24)
            directory = self.root / sid
            directory.mkdir(mode=0o700)
            env = os.environ.copy()
            env.update(
                XR_REMOTE_DIR=str(directory),
                XR_REMOTE_BRIDGE=str(Path(__file__).with_name("bridge.py")),
                XR_STATE_DIR=self.config.state_dir,
            )
            output = (directory / "output.log").open("w", encoding="utf-8")
            try:
                process = subprocess.Popen(
                    [self.config.bash, self.config.script, "--remote", section],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    start_new_session=os.name != "nt",
                )
            except OSError:
                output.close()
                shutil.rmtree(directory, ignore_errors=True)
                raise
            output.close()
            self.sessions[sid] = {
                "id": sid,
                "owner": owner,
                "directory": directory,
                "process": process,
                "state": "running",
                "created": time.monotonic(),
                "answers": {},
                "last_dialog": None,
            }
            self.active_id = sid
            threading.Thread(target=self._watch, args=(sid,), daemon=True).start()
            return self.get(sid, owner)

    def _watch(self, sid):
        session = self.sessions[sid]
        try:
            code = session["process"].wait(timeout=self.config.session_timeout)
            with self.lock:
                if session["state"] == "running":
                    session["state"] = "completed" if code == 0 else "failed"
        except subprocess.TimeoutExpired:
            with self.lock:
                self._stop(session, "timed_out")
        finally:
            with self.lock:
                if self.active_id == sid:
                    self.active_id = None
            for marker, schedule in (
                ("restart-web", self.restart_scheduler),
                ("stop-telegram", self.telegram_stopper),
            ):
                if (session["directory"] / marker).is_file():
                    try:
                        schedule(sid)
                    except (OSError, subprocess.SubprocessError):
                        LOG.error(
                            "Unable to schedule deferred control service action: %s",
                            marker,
                        )

    def _owned(self, sid, owner):
        session = self.sessions.get(sid)
        if not session:
            raise KeyError("Операция не найдена")
        if session["owner"] != owner:
            raise PermissionError("Операция принадлежит другой сессии")
        return session

    def get(self, sid, owner):
        with self.lock:
            item = self._owned(sid, owner)
            dialog = None
            if item["state"] == "running":
                try:
                    path = item["directory"] / "request.json"
                    if path.stat().st_size > 2 << 20:
                        raise ValueError("Диалог слишком большой")
                    value = json.loads(path.read_text(encoding="utf-8"))
                    if value.get("id") not in item["answers"]:
                        value["interactive"] = value.get("cmd") in INTERACTIVE
                        dialog = value
                        item["last_dialog"] = value
                except (OSError, ValueError, TypeError):
                    pass
            try:
                with (item["directory"] / "output.log").open("rb") as stream:
                    stream.seek(0, 2)
                    size = stream.tell()
                    stream.seek(max(0, size - (128 << 10)))
                    output = stream.read().decode("utf-8", "replace")
            except OSError:
                output = ""
            return {
                "id": sid,
                "state": item["state"],
                "dialog": dialog,
                "output": output,
            }

    def answer(self, sid, owner, response):
        with self.lock:
            item = self._owned(sid, owner)
            dialog_id = response.get("dialog_id")
            rc, value = response.get("rc", 0), response.get("value", "")
            if (
                not isinstance(dialog_id, str)
                or type(rc) is not int
                or rc not in (0, 1)
                or not isinstance(value, str)
                or len(value) > 1 << 20
            ):
                raise ValueError("Некорректный ответ диалога")
            answer = {"id": dialog_id, "rc": rc, "value": value}
            if dialog_id in item["answers"]:
                if item["answers"][dialog_id] == answer:
                    return self.get(sid, owner)
                raise ValueError("На диалог уже получен другой ответ")
            current = self.get(sid, owner)["dialog"]
            if (
                item["state"] != "running"
                or not current
                or current.get("id") != dialog_id
            ):
                raise ValueError("Диалог устарел")
            if not current.get("interactive"):
                raise ValueError("Прогресс не требует ответа")
            if current.get("cmd") == "yesno" and value:
                raise ValueError("Подтверждение передаётся кодом возврата")
            if rc == 0 and current.get("cmd") in (
                "menu",
                "radio",
                "check",
                "radiolist",
                "checklist",
            ):
                items = current.get("items") or []
                stride = (
                    3
                    if current["cmd"] in ("radio", "check", "radiolist", "checklist")
                    else 2
                )
                choices = set(str(v) for v in items[::stride])
                selected = (
                    value.splitlines()
                    if current["cmd"] in ("check", "checklist")
                    else [value]
                )
                if any(v not in choices for v in selected):
                    raise ValueError("Ответ не входит в варианты диалога")
            path = item["directory"] / "response.json"
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
            os.chmod(temp, 0o600)
            os.replace(temp, path)
            item["answers"][dialog_id] = answer
            return self.get(sid, owner)

    def _stop(self, item, state):
        process = item["process"]
        item["state"] = state
        if process.poll() is None:
            try:
                if os.name == "nt":
                    process.terminate()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    process.kill()
                else:
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
            except ProcessLookupError:
                pass
        if self.active_id == item["id"]:
            self.active_id = None

    def cancel(self, sid, owner):
        with self.lock:
            item = self._owned(sid, owner)
            if item["state"] == "running":
                self._stop(item, "cancelled")
            return self.get(sid, owner)

    def close(self):
        with self.lock:
            for item in self.sessions.values():
                if item["state"] == "running":
                    self._stop(item, "cancelled")
