import argparse
import getpass
import json
import os
import secrets
import sys
from pathlib import Path

from .auth import hash_password
from .config import Config


def main():
    parser = argparse.ArgumentParser(description="3x-ui_reverse control plane")
    parser.add_argument("command", nargs="?", choices=["init"])
    parser.add_argument(
        "--config",
        default=os.environ.get(
            "XR_CONTROL_CONFIG", "/opt/3x-ui_reverse/controlplane.json"
        ),
    )
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--hash-password", action="store_true")
    args = parser.parse_args()
    if args.hash_password:
        print(hash_password(sys.stdin.readline().rstrip("\r\n")))
        return
    if args.command == "init":
        path = Path(args.config)
        value = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        password = (
            sys.stdin.readline().rstrip("\r\n")
            if args.password_stdin
            else getpass.getpass("Пароль администратора: ")
        )
        value["password_hash"] = hash_password(password)
        value.setdefault("machine_token", secrets.token_urlsafe(48))
        if not value["machine_token"]:
            value["machine_token"] = secrets.token_urlsafe(48)
        value.setdefault("base_path", "/" + secrets.token_urlsafe(24) + "/")
        Config.from_value(value)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        print("Конфигурация управления сохранена")
        return
    config = Config.from_value(args.config)
    if not config.password_hash or not config.machine_token:
        parser.error("Сначала выполните init для создания пароля и машинного токена")
    import uvicorn
    from .app import create_app

    uvicorn.run(
        create_app(config),
        host=config.host,
        port=config.port,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1,::1",
        access_log=False,
    )


if __name__ == "__main__":
    main()
