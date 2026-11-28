import ipaddress
import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .catalog import CATEGORIES, DEFAULT_DIRECT, PRESETS, SERVICES, parse_list

DEFAULT = {
    "preset": "blocked-both",
    "services": [],
    "direct_services": DEFAULT_DIRECT,
    "categories": [],
    "domains": [],
    "ips": [],
    "direct_domains": [],
    "direct_ips": [],
    "platform": "auto",
}


def with_legacy_rules(policy, state_dir):
    """Overlay current global CLI custom lists without permanently copying them."""
    result = json.loads(json.dumps(policy))
    try:
        raw = json.loads((Path(state_dir) / "routing.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return result
    for rule in raw.get("custom", []):
        if rule.get("type") == "url":
            path = (
                Path(state_dir)
                / "routing-lists"
                / (
                    hashlib.sha256(rule.get("url", "").encode()).hexdigest()[:16]
                    + ".txt"
                )
            )
            text = path.read_text(encoding="utf-8") if path.exists() else ""
        else:
            text = "\n".join(rule.get("items") or [])
        parsed = parse_list(text)
        parsed["domains"] += [
            line.strip()
            for line in text.splitlines()
            if line.strip().startswith(
                ("full:", "regexp:", "keyword:", "geosite:", "ext:")
            )
        ]
        prefix = "direct_" if rule.get("action") == "direct" else ""
        for field in ("domains", "ips"):
            result[prefix + field] = list(
                dict.fromkeys(result.get(prefix + field, []) + parsed[field])
            )
    return result


def valid_domain_rule(value):
    if value.startswith("regexp:"):
        return len(value) > 7
    if value.startswith("geosite:"):
        return bool(re.fullmatch(r"geosite:[A-Za-z0-9_@!.-]+", value))
    if value.startswith("ext:"):
        return bool(re.fullmatch(r"ext:[A-Za-z0-9_.-]+:[A-Za-z0-9_@!.-]+", value))
    return bool(re.fullmatch(r"(?:(?:domain|full|keyword):)?[a-zA-Z0-9_*.-]+", value))


def validate_policy(value):
    if not isinstance(value, dict):
        raise ValueError("Ожидается объект политики")
    result = dict(DEFAULT)
    result.update({k: v for k, v in value.items() if k in DEFAULT})
    if result["preset"] not in {p["id"] for p in PRESETS}:
        raise ValueError("Неизвестный пресет")
    if result["preset"] == "all-vpn" and not (
        value.get("confirm_all") is True
        and value.get("confirm_phrase") == "ВЕСЬ ТРАФИК"
    ):
        raise ValueError("Весь трафик: нужны оба подтверждения и фраза ВЕСЬ ТРАФИК")
    if result["platform"] not in ("auto", "android", "ios", "desktop"):
        raise ValueError("Неизвестная платформа")
    for field in (
        "services",
        "direct_services",
        "categories",
        "domains",
        "ips",
        "direct_domains",
        "direct_ips",
    ):
        values = result[field]
        if (
            not isinstance(values, list)
            or len(values) > 2000
            or any(
                not isinstance(v, str)
                or len(v) > 253
                or any(c in v for c in "\r\n\x00,")
                for v in values
            )
        ):
            raise ValueError("Некорректный список: " + field)
        result[field] = list(dict.fromkeys(values))
    for field in ("services", "direct_services"):
        if set(result[field]) - {s["id"] for s in SERVICES}:
            raise ValueError("Неизвестный сервис")
    if set(result["categories"]) - {c["id"] for c in CATEGORIES}:
        raise ValueError("Неизвестная категория")
    for field in ("domains", "direct_domains"):
        if any(not valid_domain_rule(domain) for domain in result[field]):
            raise ValueError("Некорректный домен")
    for field in ("ips", "direct_ips"):
        try:
            result[field] = [
                (
                    ip
                    if re.fullmatch(r"geoip:!?[A-Za-z0-9_-]+", ip)
                    else str(ipaddress.ip_network(ip, strict=False))
                )
                for ip in result[field]
            ]
        except ValueError as error:
            raise ValueError("Некорректная IP-сеть") from error
    return result


class PolicyStore:
    def __init__(self, filename):
        self.filename = str(filename)
        Path(filename).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS policies(scope TEXT NOT NULL,target TEXT NOT NULL,policy TEXT NOT NULL,PRIMARY KEY(scope,target))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)"
            )
        os.chmod(self.filename, 0o600)

    def migrate_legacy(self, state_dir):
        """Snapshot existing rule behavior once; do not alter the old routing file."""
        with self.connect() as db:
            if db.execute(
                "SELECT 1 FROM metadata WHERE key='legacy_migrated'"
            ).fetchone():
                return
            legacy = Path(state_dir) / "routing.json"
            if (
                legacy.exists()
                and not db.execute(
                    "SELECT 1 FROM policies WHERE scope='global'"
                ).fetchone()
            ):
                raw = json.loads(legacy.read_text(encoding="utf-8"))
                mode = raw.get("mode", "off")
                migrated = json.loads(json.dumps(DEFAULT))
                migrated["preset"] = (
                    "blocked-both"
                    if mode in ("blocked-proxy", "blocked-vpn")
                    else "all-vpn"
                )
                if mode == "ru-direct":
                    migrated["direct_domains"] += [
                        "geosite:category-ru",
                        "geosite:ru-available-only-inside",
                        "domain:ru",
                        "domain:su",
                        "domain:xn--p1ai",
                    ]
                    migrated["direct_ips"].append("geoip:ru")
                db.execute(
                    "INSERT INTO policies(scope,target,policy) VALUES('global','',?)",
                    (json.dumps(migrated, ensure_ascii=False),),
                )
            db.execute("INSERT INTO metadata(key,value) VALUES('legacy_migrated','1')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.filename, timeout=15)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    def key(self, scope, target):
        if scope not in ("global", "group", "user"):
            raise ValueError("scope должен быть global, group или user")
        if scope == "global":
            return scope, ""
        if (
            not isinstance(target, str)
            or not target
            or len(target) > 256
            or any(c in target for c in "\r\n\0")
        ):
            raise ValueError("Нужен корректный target")
        return scope, target

    def stored(self, scope, target):
        scope, target = self.key(scope, target)
        with self.connect() as db:
            row = db.execute(
                "SELECT policy FROM policies WHERE scope=? AND target=?",
                (scope, target),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def resolve(self, user="", group=""):
        for scope, target in (("user", user), ("group", group), ("global", "")):
            if scope != "global" and not target:
                continue
            policy = self.stored(scope, target)
            if policy is not None:
                return {
                    "resolved": policy,
                    "source": {"scope": scope, "target": target},
                }
        return {
            "resolved": json.loads(json.dumps(DEFAULT)),
            "source": {"scope": "global", "target": ""},
        }

    def get(self, scope="global", target="", group=""):
        scope, target = self.key(scope, target)
        resolved = self.resolve(
            target if scope == "user" else "",
            group if scope == "user" else target if scope == "group" else "",
        )
        return {
            "scope": scope,
            "target": target,
            "policy": self.stored(scope, target),
            **resolved,
        }

    def put(self, scope, target, policy):
        scope, target = self.key(scope, target)
        policy = validate_policy(policy)
        with self.connect() as db:
            db.execute(
                "INSERT INTO policies(scope,target,policy) VALUES(?,?,?) ON CONFLICT(scope,target) DO UPDATE SET policy=excluded.policy",
                (scope, target, json.dumps(policy, ensure_ascii=False)),
            )
        return self.get(scope, target)

    def delete(self, scope, target):
        scope, target = self.key(scope, target)
        with self.connect() as db:
            db.execute(
                "DELETE FROM policies WHERE scope=? AND target=?", (scope, target)
            )

    def rename_group(self, old, new):
        self.key("group", old)
        self.key("group", new)
        if old == new:
            return
        with self.connect() as db:
            db.execute("DELETE FROM policies WHERE scope='group' AND target=?", (new,))
            db.execute(
                "UPDATE policies SET target=? WHERE scope='group' AND target=?",
                (new, old),
            )
