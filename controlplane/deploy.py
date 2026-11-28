"""Keep service configuration in sync with the existing root-owned installer state."""

import argparse
import json
import os
from pathlib import Path
import secrets


def save(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + "." + secrets.token_hex(6))
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def sync_config(args) -> bool:
    path = Path(args.config)
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    config = dict(previous)
    root = path.parent
    config.update(
        webui_enabled=bool(getattr(args, "webui_enabled", 0)),
        state_dir=str(root),
        script="/usr/local/sbin/3x-ui_reverse",
        helper=str(root / "xr_helper.py"),
        static_dir=str(root / "controlplane/webui/dist"),
        base_path="/" + args.path.strip("/") + "/",
        host="127.0.0.1",
        port=args.port,
        domain=args.domain,
        public_origin="https://" + args.domain,
        panel_port=args.panel_port,
        panel_path=args.panel_path,
        sub_port=args.sub_port,
        sub_path=args.sub_path,
        json_path=args.json_path,
        clash_path=args.clash_path,
        subscription_upstream="http://127.0.0.1:" + str(args.sub_port),
    )
    if config == previous:
        return False
    save(path, config)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--path", required=True)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--panel-port", required=True, type=int)
    parser.add_argument("--panel-path", required=True)
    parser.add_argument("--sub-port", required=True, type=int)
    parser.add_argument("--sub-path", required=True)
    parser.add_argument("--json-path", required=True)
    parser.add_argument("--clash-path", required=True)
    parser.add_argument("--webui-enabled", type=int, choices=(0, 1), default=0)
    args = parser.parse_args()
    print("changed" if sync_config(args) else "unchanged")


if __name__ == "__main__":
    main()
