"""Local authenticated API access for the Bash manager. Never invokes a shell."""

import json
import os
from pathlib import Path
import sys
import urllib.parse
import urllib.request


def main():
    config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    command, *args = sys.argv[2:]
    base = "http://127.0.0.1:%s%sapi/" % (config["port"], config["base_path"])
    if command == "bot-env":
        token, admins = sys.stdin.read().splitlines()[:2]
        text = "\n".join(
            [
                "TELEGRAM_BOT_TOKEN=" + token,
                "TELEGRAM_ADMIN_IDS=" + admins,
                "XR_CONTROL_URL=" + base.removesuffix("api/"),
                "XR_CONTROL_TOKEN=" + config["machine_token"],
                "",
                "TELEGRAM_STATE_FILE="
                + str(Path(sys.argv[1]).parent / "telegram-state.json"),
                "",
            ]
        )
        with open(args[0], "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(args[0], 0o600)
        return

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(route, body=None, method=None):
        headers = {"Authorization": "Bearer " + config["machine_token"]}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            base + route, data=data, headers=headers, method=method
        )
        with opener.open(req, timeout=120) as response:
            return json.load(response)

    if command == "presets":
        for preset in request("catalog")["presets"]:
            label = preset["label"]
            if preset["id"] == "all-vpn":
                label = "{red}" + label + "{/}"
            print(preset["id"] + "\t" + label)
        return
    scope, target = args[:2]
    route = "policies?" + urllib.parse.urlencode({"scope": scope, "target": target})
    if command == "reset":
        request(route, method="DELETE")
        return
    policy = request(route)["resolved"]
    if command == "preset":
        print(policy["preset"])
    elif command == "legacy-mode":
        mode, phrase, confirmed = args[2:]
        if mode not in ("off", "ru-direct", "blocked-proxy", "blocked-vpn"):
            raise ValueError("Режим: off, ru-direct или blocked-proxy")
        policy["preset"] = (
            "blocked-both" if mode in ("blocked-proxy", "blocked-vpn") else "all-vpn"
        )
        if mode == "ru-direct":
            policy["direct_domains"] = list(
                dict.fromkeys(
                    policy["direct_domains"]
                    + [
                        "geosite:category-ru",
                        "geosite:ru-available-only-inside",
                        "domain:ru",
                        "domain:su",
                        "domain:xn--p1ai",
                    ]
                )
            )
            policy["direct_ips"] = list(
                dict.fromkeys(policy["direct_ips"] + ["geoip:ru"])
            )
        if policy["preset"] == "all-vpn":
            if confirmed != "1" or phrase != "ВЕСЬ ТРАФИК":
                raise ValueError('Нужны --confirm-all --confirm-phrase "ВЕСЬ ТРАФИК"')
            policy.update(confirm_all=True, confirm_phrase=phrase)
        request(route, policy, method="PUT")
        print("Пресет обновлён в персональных подписках.")
    elif command == "choices":
        field = args[2]
        catalog = request("catalog")
        entries = catalog["categories" if field == "categories" else "services"]
        selected = set(policy.get(field) or [])
        for entry in entries:
            print(
                "%s\t%s\t%s"
                % (
                    entry["id"],
                    entry.get("name") or entry.get("label"),
                    "ON" if entry["id"] in selected else "OFF",
                )
            )
    elif command == "save":
        preset, services, direct, categories, confirm = args[2:]
        policy.update(
            preset=preset,
            services=services.splitlines(),
            direct_services=direct.splitlines(),
            categories=categories.splitlines(),
        )
        if confirm == "ВЕСЬ ТРАФИК":
            policy.update(confirm_all=True, confirm_phrase=confirm)
        request(route, policy, method="PUT")
        print(
            "Правила сохранены. Они применятся при обновлении подписки и переподключении клиента."
        )
    else:
        raise ValueError("Unknown local control command")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Ошибка: " + str(error), file=sys.stderr)
        raise SystemExit(1)
