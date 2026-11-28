"""File transport for the existing Bash dialogs, including command substitutions."""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sys
import time


def atomic_json(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + "." + secrets.token_hex(6))
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_request(request: dict) -> dict:
    request = dict(request, id=secrets.token_urlsafe(18))
    if request.get("file"):
        request["text"] = Path(request.pop("file")).read_text(
            encoding="utf-8", errors="replace"
        )
    return request


def exchange(directory: Path, request: dict, timeout: float = 1800) -> tuple[int, str]:
    request = prepare_request(request)
    atomic_json(directory / "request.json", request)
    if request.get("cmd") in ("gauge", "splash", "suspend", "resume"):
        return 0, ""
    if (directory / "restart-web").exists():
        # A changed public domain may already make the old browser URL unreachable.
        # Finish reports and leave nested menus so the post-exit restart can run.
        return (0, "") if request.get("cmd") in ("msg", "text") else (1, "")
    deadline = time.monotonic() + timeout
    watch = request.get("watch")
    while time.monotonic() < deadline:
        if (directory / "cancelled").exists():
            return 1, ""
        if watch:
            watched = Path(watch)
            if not watched.exists():
                return 4, ""
            stat = watched.stat()
            if stat.st_atime_ns > stat.st_mtime_ns:
                return 3, ""
            if request.get("expires") and time.time() >= float(request["expires"]):
                return 4, ""
        try:
            response = json.loads(
                (directory / "response.json").read_text(encoding="utf-8")
            )
            if response.get("id") == request["id"]:
                rc = response.get("rc", 1)
                value = response.get("value", "")
                if isinstance(rc, int) and rc in (0, 1) and isinstance(value, str):
                    return rc, value
        except (FileNotFoundError, ValueError):
            pass
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    return 1, ""


def main() -> int:
    directory = Path(sys.argv[1]).resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("Remote session directory is missing")
    request = json.load(sys.stdin)
    rc, value = exchange(directory, request)
    sys.stdout.write(value)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
