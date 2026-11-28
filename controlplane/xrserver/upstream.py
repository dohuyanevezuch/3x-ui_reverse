import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request


class HelperSnapshot:
    def __init__(self, config):
        self.config = config
        self.lock = threading.Lock()
        self.cached = None
        self.expires = 0

    def __call__(self):
        with self.lock:
            if self.cached is not None and time.monotonic() < self.expires:
                return self.cached
            env = os.environ.copy()
            env["XR_STATE_DIR"] = self.config.state_dir
            try:
                result = subprocess.run(
                    [sys.executable, self.config.helper, "control-snapshot"],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                    check=True,
                )
                value = json.loads(result.stdout)
                if not isinstance(value, dict) or not all(
                    isinstance(value.get(k), list)
                    for k in ("users", "groups", "inbounds")
                ):
                    raise ValueError("Некорректный снимок панели")
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                raise RuntimeError(
                    "Не удалось получить данные локальной панели"
                ) from error
            self.cached, self.expires = value, time.monotonic() + 3
            return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_subscription(config, path, query, user_agent, accept=""):
    url = config.subscription_upstream.rstrip("/") + path
    if query:
        url += "?" + query
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": accept or "*/*",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urllib.request.build_opener(NoRedirect).open(
            request, timeout=config.upstream_timeout
        ) as response:
            body = response.read((32 << 20) + 1)
            if len(body) > 32 << 20:
                raise ValueError("Подписка слишком большая")
            return response.status, body, dict(response.headers.items())
    except urllib.error.HTTPError as error:
        return error.code, error.read(65536), dict(error.headers.items())
