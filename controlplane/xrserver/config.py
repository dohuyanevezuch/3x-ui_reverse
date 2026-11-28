import json
import os
from dataclasses import dataclass, fields
from pathlib import Path
from urllib.parse import urlsplit


@dataclass
class Config:
    webui_enabled: bool = True
    state_dir: str = "/opt/3x-ui_reverse"
    script: str = "/usr/local/sbin/3x-ui_reverse"
    helper: str = "/opt/3x-ui_reverse/xr_helper.py"
    static_dir: str = "/opt/3x-ui_reverse/controlplane/webui/dist"
    base_path: str = "/control/"
    host: str = "127.0.0.1"
    port: int = 8766
    domain: str = "localhost"
    public_origin: str = ""
    password_hash: str = ""
    machine_token: str = ""
    database_path: str = ""
    subscription_upstream: str = ""
    sub_port: int = 2096
    sub_path: str = "/sub/"
    json_path: str = "/json/"
    clash_path: str = "/clash/"
    panel_path: str = ""
    panel_port: int = 2053
    session_timeout: int = 1800
    upstream_timeout: int = 20
    secure_cookies: bool = True
    session_ttl: int = 43200
    bash: str = "bash"
    catalog_refresh: bool = True

    def __post_init__(self):
        self.base_path = "/" + self.base_path.strip("/") + "/"
        if self.base_path == "//" or any(
            x in self.base_path for x in ("..", "?", "#", "%", "\\")
        ):
            raise ValueError("Некорректный base_path")
        for key in ("sub_path", "json_path", "clash_path"):
            path = getattr(self, key)
            setattr(self, key, "/" + path.strip("/") + "/")
        self.public_origin = (self.public_origin or "https://" + self.domain).rstrip(
            "/"
        )
        self.database_path = self.database_path or str(
            Path(self.state_dir) / "controlplane.sqlite3"
        )
        self.subscription_upstream = (
            self.subscription_upstream or f"http://127.0.0.1:{self.sub_port}"
        )
        upstream = urlsplit(self.subscription_upstream)
        if (
            upstream.scheme not in ("http", "https")
            or upstream.hostname not in ("127.0.0.1", "::1", "localhost")
            or upstream.username
            or upstream.query
            or upstream.fragment
        ):
            raise ValueError("subscription_upstream должен указывать на loopback")
        if self.host not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Control plane должен слушать только loopback")

    @classmethod
    def from_value(cls, value=None):
        if isinstance(value, cls):
            return value
        if value is None or isinstance(value, (str, Path)):
            with open(
                value
                or os.environ.get(
                    "XR_CONTROL_CONFIG", "/opt/3x-ui_reverse/controlplane.json"
                ),
                encoding="utf-8",
            ) as stream:
                value = json.load(stream)
        aliases = {
            "root_dir": "state_dir",
            "script_path": "script",
            "helper_path": "helper",
            "web_root": "static_dir",
            "admin_password_hash": "password_hash",
        }
        options = {aliases.get(k, k): v for k, v in value.items()}
        return cls(
            **{k: v for k, v in options.items() if k in {f.name for f in fields(cls)}}
        )
