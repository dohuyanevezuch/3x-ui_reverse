"""Behavioral contracts for policies, adapters, API authorization and gateway."""

import base64
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "controlplane"))


def test_optional_webui_hides_pages_while_local_api_keeps_working(tmp_path):
    from fastapi.testclient import TestClient
    from xrserver.app import create_app

    (tmp_path / "index.html").write_text("private console")
    app = create_app(
        {
            "state_dir": str(tmp_path),
            "static_dir": str(tmp_path),
            "base_path": "/private/",
            "webui_enabled": False,
            "catalog_refresh": False,
        }
    )
    with TestClient(app) as client:
        assert client.get("/private/").status_code == 404
        assert client.get("/private/index.html").status_code == 404
        assert client.get("/private/api/auth/session").status_code == 401


def test_policy_inheritance_and_double_confirmation(tmp_path):
    from xrserver.policies import PolicyStore

    store = PolicyStore(tmp_path / "policies.db")
    assert store.resolve("alice", "family")["resolved"]["preset"] == "blocked-both"
    store.put("group", "family", {"preset": "essentials"})
    assert store.resolve("alice", "family")["source"] == {
        "scope": "group",
        "target": "family",
    }
    store.put("user", "alice", {"preset": "custom", "direct_services": ["sber"]})
    assert store.resolve("alice", "family")["resolved"]["direct_services"] == ["sber"]
    with pytest.raises(ValueError):
        store.put("global", "", {"preset": "all-vpn", "confirm_all": True})
    store.put(
        "global",
        "",
        {"preset": "all-vpn", "confirm_all": True, "confirm_phrase": "ВЕСЬ ТРАФИК"},
    )
    assert "confirm_phrase" not in store.get("global", "")["policy"]
    store.delete("user", "alice")
    assert store.resolve("alice", "family")["resolved"]["preset"] == "essentials"
    with pytest.raises(ValueError):
        store.put(
            "global", "", {"preset": "custom", "direct_domains": ["x\nmalformed"]}
        )


def test_group_rename_moves_override_and_replaces_only_stale_destination(tmp_path):
    from xrserver.policies import PolicyStore

    store = PolicyStore(tmp_path / "policies.db")
    store.put("group", "Old Group", {"preset": "essentials"})
    store.put("group", "New Group", {"preset": "custom"})
    store.rename_group("Old Group", "New Group")
    assert store.get("group", "Old Group")["policy"] is None
    assert store.resolve("alice", "New Group")["resolved"]["preset"] == "essentials"
    store.rename_group("Absent Group", "New Group")
    assert store.get("group", "New Group")["policy"] is None


def test_default_bypass_and_essentials_are_selective():
    from xrserver.adapters import rules_for
    from xrserver.policies import DEFAULT

    rules = rules_for(DEFAULT, {})
    assert "com.yandex.browser" in rules["packages"]
    assert "ru.sberbankmobile" in rules["packages"]
    essentials = rules_for({"preset": "essentials"}, {})
    assert "domain:youtube.com" in essentials["proxy_domains"]
    assert "domain:gemini.google.com" in essentials["proxy_domains"]
    assert "domain:spotify.com" not in essentials["proxy_domains"]


def test_company_bypass_also_removes_community_subdomain_matches():
    from xrserver.adapters import rules_for

    rules = rules_for(
        {"preset": "custom", "categories": ["block"], "direct_services": ["yandex"]},
        {
            "block": {
                "domains": [
                    "domain:music.yandex.ru",
                    "full:disk.yandex.ru",
                    "domain:other.example",
                ],
                "ips": [],
            }
        },
    )
    assert rules["proxy_domains"] == ["domain:other.example"]


def test_v2raytun_link_subscription_receives_its_native_routing_header():
    from xrserver.adapters import adapt_subscription

    raw = b"vless://uuid@node:443#first\n"
    body, headers = adapt_subscription(
        raw, {}, "links", {"preset": "essentials"}, "v2RayTun Android", {}
    )
    assert body == raw
    routing = json.loads(base64.b64decode(headers["routing"]))
    assert routing["name"] == "3x-ui_reverse"
    assert any(
        "domain:youtube.com" in rule.get("domain", [])
        and rule["outboundTag"] == "proxy"
        for rule in routing["rules"]
    )
    assert routing["rules"][-1]["outboundTag"] == "direct"


def test_large_v2raytun_profile_uses_body_header_and_preserves_encoded_nodes():
    from xrserver.adapters import adapt_subscription

    raw = b"vless://uuid@node:443#first\n"
    lists = {
        "block": {
            "domains": [f"domain:site-{i}.example" for i in range(4000)],
            "ips": [],
        }
    }
    body, headers = adapt_subscription(
        base64.b64encode(raw),
        {},
        "links",
        {"preset": "blocked-ru"},
        "v2RayTun Android",
        lists,
    )
    decoded = base64.b64decode(body)
    assert decoded.startswith(b"#routing: ")
    assert decoded.endswith(raw)
    routing = json.loads(
        base64.b64decode(decoded.splitlines()[0].removeprefix(b"#routing: "))
    )
    assert any(
        "domain:site-3999.example" in rule.get("domain", [])
        for rule in routing["rules"]
    )
    assert "routing" not in headers


def test_large_link_profile_is_delivered_in_body_without_losing_nodes():
    from xrserver.adapters import adapt_subscription

    raw = b"vless://uuid@node:443#first\nss://secret@other:443#second\n"
    lists = {
        "block": {
            "domains": [f"domain:site-{i}.example" for i in range(4000)],
            "ips": [],
        }
    }
    body, headers = adapt_subscription(
        base64.b64encode(raw),
        {},
        "links",
        {"preset": "blocked-ru"},
        "Happ Android",
        lists,
    )
    assert len(headers.get("routing", "")) < 8000
    decoded = base64.b64decode(body)
    assert decoded.startswith(raw)
    link = decoded.splitlines()[-1].decode()
    profile = json.loads(base64.b64decode(link.rsplit("/", 1)[-1]))
    assert "domain:site-3999.example" in profile["ProxySites"]


def test_first_run_migrates_saved_routing_and_cached_custom_sources(tmp_path):
    import hashlib
    from xrserver.policies import PolicyStore

    source = "https://example.com/custom.txt"
    (tmp_path / "routing-lists").mkdir()
    (
        tmp_path
        / "routing-lists"
        / (hashlib.sha256(source.encode()).hexdigest()[:16] + ".txt")
    ).write_text("cached.example\n203.0.113.0/24")
    (tmp_path / "routing.json").write_text(
        json.dumps(
            {
                "mode": "blocked-proxy",
                "custom": [
                    {
                        "action": "direct",
                        "type": "domains",
                        "items": ["bank.example", "192.0.2.0/24"],
                    },
                    {"action": "proxy", "type": "url", "url": source},
                ],
            }
        )
    )
    store = PolicyStore(tmp_path / "policies.db")
    store.migrate_legacy(tmp_path)
    resolved = store.resolve()["resolved"]
    assert resolved["preset"] == "blocked-both"
    assert "domain:bank.example" not in resolved["direct_domains"]
    from xrserver.policies import with_legacy_rules

    runtime = with_legacy_rules(resolved, tmp_path)
    assert "domain:bank.example" in runtime["direct_domains"]
    assert "192.0.2.0/24" in runtime["direct_ips"]
    assert "domain:cached.example" in runtime["domains"]
    store.put("global", "", {"preset": "essentials"})
    store.migrate_legacy(tmp_path)
    assert store.resolve()["resolved"]["preset"] == "essentials"


def test_migrated_ru_direct_can_be_edited_without_losing_prefixed_rules(tmp_path):
    from xrserver.policies import PolicyStore

    (tmp_path / "routing.json").write_text(
        json.dumps(
            {
                "mode": "ru-direct",
                "custom": [
                    {
                        "type": "domains",
                        "action": "direct",
                        "items": ["regexp:.*example\\.com$", "ext:custom.dat:trusted"],
                    }
                ],
            }
        )
    )
    store = PolicyStore(tmp_path / "policies.db")
    store.migrate_legacy(tmp_path)
    value = store.resolve()["resolved"]
    value.update(preset="custom")
    store.put("global", "", value)
    saved = store.resolve()["resolved"]
    assert "geosite:category-ru" in saved["direct_domains"]
    assert "geoip:ru" in saved["direct_ips"]
    from xrserver.policies import with_legacy_rules

    assert (
        "ext:custom.dat:trusted" in with_legacy_rules(saved, tmp_path)["direct_domains"]
    )


def test_legacy_geodata_rules_emit_valid_adapters_and_expose_external_requirements():
    import yaml
    from xrserver.adapters import adapt_subscription

    policy = {
        "preset": "custom",
        "direct_domains": ["geosite:category-ru", "ext:custom.dat:trusted"],
        "direct_ips": ["geoip:ru"],
    }
    original = {
        "proxies": [
            {
                "name": "node",
                "type": "vless",
                "server": "host",
                "port": 443,
                "uuid": "id",
            }
        ]
    }
    body, headers = adapt_subscription(
        yaml.safe_dump(original).encode(), {}, "mihomo", policy, "Mihomo", {}
    )
    doc = yaml.safe_load(body)
    assert "GEOSITE,category-ru,DIRECT" in doc["rules"]
    assert "GEOIP,ru,DIRECT,no-resolve" in doc["rules"]
    assert doc["geox-url"]["geosite"].startswith("https://github.com/runetfreedom/")
    assert headers["x-xr-routing-warning"] == "external-geodata-required"


def test_xray_expands_runet_ru_only_category_without_requiring_special_dat_file():
    from xrserver.adapters import adapt_subscription

    node = {
        "outbounds": [{"tag": "proxy", "protocol": "vless", "settings": {"vnext": []}}]
    }
    policy = {
        "preset": "custom",
        "direct_domains": ["geosite:ru-available-only-inside", "domain:ru"],
    }
    cache = {"ru-only": {"domains": ["domain:national-service.com"], "ips": []}}
    body, headers = adapt_subscription(
        json.dumps(node).encode(), {}, "xray", policy, "v2rayNG", cache
    )
    rules = json.loads(body)["routing"]["rules"]
    domain_rules = [v for rule in rules for v in rule.get("domain", [])]
    assert "geosite:ru-available-only-inside" not in domain_rules
    assert "domain:national-service.com" in domain_rules
    body, headers = adapt_subscription(
        json.dumps(node).encode(), {}, "xray", policy, "v2rayNG", {}
    )
    assert "runet-ru-only-list-missing" in headers["x-xr-routing-warning"]
    assert "geosite:ru-available-only-inside" not in body.decode()


def test_blocked_presets_distinguish_geoblocking_and_never_proxy_ru_only_sites():
    from xrserver.adapters import rules_for

    cached = {
        "block": {"domains": ["domain:blocked.example"]},
        "geoblock": {"domains": ["domain:foreign-blocks-ru.example"]},
        "inside": {
            "domains": ["domain:blocked.example", "domain:foreign-blocks-ru.example"]
        },
        "outside": {"domains": ["domain:ru-only.example"]},
    }
    ru = rules_for({"preset": "blocked-ru"}, cached)
    assert "domain:blocked.example" in ru["proxy_domains"]
    assert "domain:foreign-blocks-ru.example" not in ru["proxy_domains"]
    both = rules_for({"preset": "blocked-both"}, cached)
    assert "domain:foreign-blocks-ru.example" in both["proxy_domains"]
    assert "domain:ru-only.example" not in both["proxy_domains"]


def test_mihomo_old_routing_cannot_override_selected_policy():
    import yaml
    from xrserver.adapters import adapt_subscription

    document = {
        "proxies": [
            {
                "name": "node",
                "type": "vless",
                "server": "host",
                "port": 443,
                "uuid": "id",
            }
        ],
        "rules": ["DOMAIN-SUFFIX,spotify.com,node", "MATCH,node"],
    }
    body, _ = adapt_subscription(
        yaml.safe_dump(document).encode(),
        {},
        "mihomo",
        {"preset": "essentials"},
        "Mihomo",
        {},
    )
    rules = yaml.safe_load(body)["rules"]
    assert "DOMAIN-SUFFIX,spotify.com,node" not in rules
    assert rules[-1] == "MATCH,DIRECT"


def test_client_platform_hint_and_policy_removal_clear_stale_metadata():
    from xrserver.adapters import adapt_subscription

    body = b"vless://uuid@host:443"
    policy = {"preset": "custom", "direct_services": ["sber"]}
    _, android = adapt_subscription(
        body, {}, "links", policy, "Happ/3.0", {}, platform_hint="Android"
    )
    assert android["per-app-proxy-mode"] == "bypass"
    _, ios = adapt_subscription(
        body,
        {"per-app-proxy-mode": "bypass", "per-app-proxy-list-set": "stale"},
        "links",
        policy,
        "Happ/3.0",
        {},
        platform_hint="iOS",
    )
    assert not any(k.startswith("per-app") for k in ios)
    _, disabled = adapt_subscription(
        body,
        {"routing-enable": "0", "per-app-proxy-list-set": "stale"},
        "links",
        {"preset": "custom", "direct_services": []},
        "Happ Android",
        {},
    )
    assert disabled["per-app-proxy-mode"] == "off"
    assert "stale" not in disabled.values()
    assert disabled["routing-enable"] == "1"
    _, incy = adapt_subscription(
        body,
        {},
        "links",
        {"preset": "custom", "direct_services": []},
        "INCY Android",
        {},
    )
    assert incy["per-app-proxy-enable"] == "0"


def test_html_subscription_page_is_preserved():
    from xrserver.adapters import adapt_subscription

    original = (
        b"<!doctype html><html><body>Existing personal landing page</body></html>"
    )
    body, headers = adapt_subscription(
        original,
        {
            "content-type": "text/html; charset=utf-8",
            "subscription-userinfo": "total=4",
        },
        "links",
        {"preset": "blocked-both"},
        "Mozilla/5",
        {},
    )
    assert body == original
    assert headers["subscription-userinfo"] == "total=4"
    assert "routing" not in headers


def test_list_refresh_failure_retains_last_good_copy_and_reports_error(
    tmp_path, monkeypatch
):
    import xrserver.catalog as module

    calls = []

    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(200 if len(calls) == 1 else 503)
            self.end_headers()
            self.wfile.write(b"good.example\n192.0.2.0/24")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Source)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(
        module,
        "CATEGORIES",
        [{"id": "test", "source": f"http://127.0.0.1:{server.server_port}/list"}],
    )
    cache = module.ListCache(tmp_path)
    try:
        cache.refresh()
        assert cache.load()["test"]["domains"] == ["domain:good.example"]
        cache.refresh()
        value = cache.load()["test"]
        assert value["domains"] == ["domain:good.example"]
        assert value.get("error")
    finally:
        server.shutdown()
        thread.join()


def test_init_config_preserves_existing_machine_token_and_hashes_password(tmp_path):
    import os
    import subprocess
    from xrserver.auth import verify_password

    config = tmp_path / "controlplane.json"
    config.write_text(
        json.dumps(
            {
                "state_dir": str(tmp_path),
                "base_path": "/same/",
                "machine_token": "preserved-token",
            }
        )
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "xrserver",
            "init",
            "--config",
            str(config),
            "--password-stdin",
        ],
        input="test-password-123\n",
        text=True,
        capture_output=True,
        env=os.environ.copy(),
    )
    assert completed.returncode == 0, completed.stderr
    data = json.loads(config.read_text())
    assert verify_password("test-password-123", data["password_hash"])
    assert data["machine_token"] == "preserved-token"
    assert data["base_path"] == "/same/"
    assert "test-password-123" not in completed.stdout + completed.stderr


def test_adapters_preserve_nodes_metadata_and_direct_precedence():
    from xrserver.adapters import adapt_subscription

    policy = {
        "preset": "custom",
        "services": ["sber"],
        "direct_services": ["sber"],
        "categories": [],
    }
    nodes = (
        b"vless://id@example.com:443?security=reality#test\nss://secret@host:443#two\n"
    )
    encoded = base64.b64encode(nodes)
    body, headers = adapt_subscription(
        encoded,
        {"subscription-userinfo": "upload=1; download=2; total=3; expire=4"},
        "links",
        policy,
        "Happ Android",
        {},
    )
    assert body == encoded
    assert headers["subscription-userinfo"] == "upload=1; download=2; total=3; expire=4"
    assert headers["per-app-proxy-mode"] == "bypass"
    assert "ru.sberbankmobile" in headers["per-app-proxy-list-set"]
    _, incy = adapt_subscription(nodes, {}, "links", policy, "INCY Android", {})
    assert incy["per-app-proxy-enable"] == "1"
    assert "ru.sberbankmobile" in incy["per-app-proxy-list"]
    _, ios = adapt_subscription(nodes, {}, "links", policy, "Happ iOS", {})
    assert not any(k.startswith("per-app") for k in ios)
    profile = json.loads(base64.b64decode(ios["routing"].rsplit("/", 1)[-1]))
    assert "domain:sberbank.ru" in profile["DirectSites"]
    assert "domain:sberbank.ru" not in profile["ProxySites"]
    xray = [
        {
            "remarks": "node",
            "outbounds": [
                {"tag": "upstream", "protocol": "vless", "settings": {"vnext": []}}
            ],
        }
    ]
    transformed, _ = adapt_subscription(
        json.dumps(xray).encode(), {}, "xray", policy, "v2rayNG", {}
    )
    xdoc = json.loads(transformed)[0]
    assert xdoc["outbounds"][0] == xray[0]["outbounds"][0]
    assert xdoc["remarks"] == "node"
    assert xdoc["routing"]["rules"][0]["outboundTag"] == "direct"
    import yaml

    clash = {
        "proxies": [
            {
                "name": "a",
                "type": "vless",
                "server": "example.com",
                "port": 443,
                "uuid": "id",
            }
        ],
        "proxy-groups": [{"name": "Choose", "type": "select", "proxies": ["a"]}],
    }
    result, _ = adapt_subscription(
        yaml.safe_dump(clash).encode(), {}, "mihomo", policy, "Clash Android", {}
    )
    parsed = yaml.safe_load(result)
    assert parsed["proxies"] == clash["proxies"]
    assert "PROCESS-NAME,ru.sberbankmobile,DIRECT" in parsed["rules"]
    assert parsed["rules"][-1] == "MATCH,DIRECT"


def make_client(tmp_path, **extra):
    from fastapi.testclient import TestClient
    from xrserver.app import create_app
    from xrserver.auth import hash_password

    config = {
        "state_dir": str(tmp_path),
        "base_path": "/secret-path/",
        "public_origin": "https://testserver",
        "password_hash": hash_password("correct-password"),
        "machine_token": "bot-token",
        "secure_cookies": False,
        "catalog_refresh": False,
        **extra,
    }
    app = create_app(config)
    app.state.snapshot_provider = lambda: {
        "users": [{"email": "alice", "group": "family", "subId": "sub-token"}],
        "groups": ["family"],
        "inbounds": [{"id": 1}],
        "stats": {"online": 1},
    }
    return TestClient(app, base_url="http://testserver", client=("127.0.0.1", 55000))


def test_api_auth_origin_csrf_and_inheritance(tmp_path):
    with make_client(tmp_path) as client:
        assert client.get("/secret-path/api/catalog").status_code == 401
        assert client.get("/api/catalog").status_code == 404
        assert (
            client.post(
                "/secret-path/api/auth/login",
                json={"password": "wrong"},
                headers={"Origin": "https://testserver"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/secret-path/api/auth/login",
                json={"password": "correct-password"},
                headers={"Origin": "https://evil"},
            ).status_code
            == 403
        )
        login = client.post(
            "/secret-path/api/auth/login",
            json={"password": "correct-password"},
            headers={"Origin": "https://testserver"},
        )
        assert login.status_code == 200
        token = login.json()["csrf"]
        path = "/secret-path/api/policies?scope=group&target=family"
        assert client.put(path, json={"preset": "essentials"}).status_code == 403
        headers = {"Origin": "https://testserver", "X-CSRF-Token": token}
        assert (
            client.put(path, json={"preset": "essentials"}, headers=headers).status_code
            == 200
        )
        resolved = client.get(
            "/secret-path/api/policies?scope=user&target=alice"
        ).json()
        assert resolved["resolved"]["preset"] == "essentials"
        assert client.get("/secret-path/api/overview").json()["users"] == 1
        assert (
            client.put(
                "/secret-path/api/policies", json={"preset": "all-vpn"}, headers=headers
            ).status_code
            == 422
        )
        assert client.delete(path, headers=headers).status_code == 200
        assert (
            client.post("/secret-path/api/auth/logout", headers=headers).status_code
            == 200
        )
        assert client.get("/secret-path/api/overview").status_code == 401


def test_machine_token_is_loopback_only(tmp_path):
    from fastapi.testclient import TestClient

    with make_client(tmp_path) as local:
        app = local.app
        assert (
            local.get(
                "/secret-path/api/catalog",
                headers={"Authorization": "Bearer bot-token"},
            ).status_code
            == 200
        )
        with TestClient(app, client=("203.0.113.22", 999)) as remote:
            assert (
                remote.get(
                    "/secret-path/api/catalog",
                    headers={"Authorization": "Bearer bot-token"},
                ).status_code
                == 403
            )


def test_panel_pdf_download_requires_auth_and_serves_only_fixed_file(tmp_path):
    with make_client(tmp_path) as client:
        path = "/secret-path/api/downloads/panel.pdf"
        assert client.get(path).status_code == 401
        headers = {"Authorization": "Bearer bot-token"}
        assert client.get(path, headers=headers).status_code == 404
        (tmp_path / "panel.pdf").write_bytes(b"%PDF-1.7\nreport")
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        assert response.content == b"%PDF-1.7\nreport"
        assert "attachment" in response.headers["content-disposition"]
        assert (
            client.get("/secret-path/api/downloads/other", headers=headers).status_code
            == 404
        )


def test_subscription_gateway_uses_real_upstream_and_keeps_personal_url(tmp_path):
    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/sub/sub-token?format=links"
            self.send_response(200)
            self.send_header(
                "Subscription-Userinfo", "upload=1; download=2; total=3; expire=4"
            )
            self.end_headers()
            self.wfile.write(b"vless://uuid@server:443#node")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with make_client(
            tmp_path,
            subscription_upstream=f"http://127.0.0.1:{server.server_port}",
            sub_path="/sub/",
            json_path="/json/",
            clash_path="/clash/",
        ) as client:
            client.app.state.policies.put(
                "user", "alice", {"preset": "custom", "direct_services": ["sber"]}
            )
            response = client.get(
                "/sub/sub-token?format=links", headers={"User-Agent": "Happ Android"}
            )
            assert response.status_code == 200
            assert response.content == b"vless://uuid@server:443#node"
            assert response.headers["subscription-userinfo"].endswith("expire=4")
            assert "ru.sberbankmobile" in response.headers["per-app-proxy-list-set"]
            routing_file = tmp_path / "routing.json"
            routing_file.write_text(
                json.dumps(
                    {
                        "mode": "off",
                        "custom": [
                            {
                                "type": "domains",
                                "action": "direct",
                                "items": ["late-added.example"],
                            }
                        ],
                    }
                )
            )
            response = client.get(
                "/sub/sub-token?format=links", headers={"User-Agent": "Happ Android"}
            )
            profile = json.loads(
                base64.b64decode(response.headers["routing"].rsplit("/", 1)[-1])
            )
            assert "domain:late-added.example" in profile["DirectSites"]
            routing_file.write_text(json.dumps({"mode": "off", "custom": []}))
            response = client.get(
                "/sub/sub-token?format=links", headers={"User-Agent": "Happ Android"}
            )
            profile = json.loads(
                base64.b64decode(response.headers["routing"].rsplit("/", 1)[-1])
            )
            assert "domain:late-added.example" not in profile["DirectSites"]
            assert client.get("/sub/unknown").status_code == 404
    finally:
        server.shutdown()
        thread.join()


def test_sessions_ownership_answer_retry_lock_and_cancel(tmp_path):
    from xrserver.sessions import SessionManager
    from xrserver.config import Config

    worker = tmp_path / "worker.py"
    worker.write_text("""import json, os, pathlib, time
p=pathlib.Path(os.environ["XR_REMOTE_DIR"])
(p/"request.json").write_text(json.dumps({"id":"dialog-1","cmd":"input","title":"Name"}))
while not (p/"response.json").exists(): time.sleep(.02)
r=json.loads((p/"response.json").read_text())
print(r["value"], flush=True)
time.sleep(20)
""")
    config = Config(
        state_dir=str(tmp_path),
        bash=sys.executable,
        script=str(worker),
        session_timeout=5,
    )
    manager = SessionManager(config)
    try:
        session = manager.start("users", "owner-a")
        with pytest.raises(RuntimeError):
            manager.start("groups", "owner-a")
        deadline = time.monotonic() + 5
        while (
            time.monotonic() < deadline
            and not manager.get(session["id"], "owner-a")["dialog"]
        ):
            time.sleep(0.03)
        assert manager.get(session["id"], "owner-a")["dialog"]["id"] == "dialog-1"
        with pytest.raises(PermissionError):
            manager.get(session["id"], "other")
        with pytest.raises(ValueError):
            manager.answer(
                session["id"], "owner-a", {"dialog_id": "stale", "rc": 0, "value": "x"}
            )
        answer = {"dialog_id": "dialog-1", "rc": 0, "value": "Alice"}
        manager.answer(session["id"], "owner-a", answer)
        manager.answer(session["id"], "owner-a", answer)
        with pytest.raises(ValueError):
            manager.answer(session["id"], "owner-a", {**answer, "value": "Changed"})
        assert manager.cancel(session["id"], "owner-a")["state"] == "cancelled"
        assert manager.active_id is None
    finally:
        manager.close()


@pytest.mark.parametrize(
    "cmd,value",
    [("check", "Family Name\nOther Group"), ("radio", "Family Name"), ("yesno", "")],
)
def test_real_dialog_kinds_validate_membership_and_yesno(tmp_path, cmd, value):
    from xrserver.sessions import SessionManager
    from xrserver.config import Config

    dialog = {
        "id": "dialog",
        "cmd": cmd,
        "items": ["Family Name", "Family", "ON", "Other Group", "Other", "OFF"],
    }
    worker = tmp_path / "dialog.py"
    worker.write_text(
        "import os,pathlib,time\np=pathlib.Path(os.environ['XR_REMOTE_DIR'])\n(p/'request.json').write_text("
        + repr(json.dumps(dialog))
        + ")\ntime.sleep(20)\n"
    )
    manager = SessionManager(
        Config(state_dir=str(tmp_path), bash=sys.executable, script=str(worker))
    )
    try:
        session = manager.start("users", "owner")
        deadline = time.monotonic() + 5
        while (
            time.monotonic() < deadline
            and not manager.get(session["id"], "owner")["dialog"]
        ):
            time.sleep(0.02)
        with pytest.raises(ValueError):
            manager.answer(
                session["id"],
                "owner",
                {"dialog_id": "dialog", "rc": 0, "value": "invalid"},
            )
        manager.answer(
            session["id"], "owner", {"dialog_id": "dialog", "rc": 0, "value": value}
        )
    finally:
        manager.close()


def test_progress_is_visible_and_cannot_be_answered(tmp_path):
    from xrserver.sessions import SessionManager
    from xrserver.config import Config

    worker = tmp_path / "gauge.py"
    worker.write_text(
        'import os,pathlib,time\np=pathlib.Path(os.environ[\'XR_REMOTE_DIR\'])\n(p/\'request.json\').write_text(\'{"id":"progress","cmd":"gauge","percent":50}\')\ntime.sleep(20)\n'
    )
    manager = SessionManager(
        Config(state_dir=str(tmp_path), bash=sys.executable, script=str(worker))
    )
    try:
        session = manager.start("users", "owner")
        deadline = time.monotonic() + 2
        while (
            time.monotonic() < deadline
            and not manager.get(session["id"], "owner")["dialog"]
        ):
            time.sleep(0.02)
        progress = manager.get(session["id"], "owner")["dialog"]
        assert (
            progress and progress["percent"] == 50 and progress["interactive"] is False
        )
        with pytest.raises(ValueError):
            manager.answer(
                session["id"], "owner", {"dialog_id": "progress", "rc": 0, "value": ""}
            )
    finally:
        manager.close()


@pytest.mark.parametrize(
    "code,state",
    [("import time; time.sleep(20)", "timed_out"), ("raise SystemExit(7)", "failed")],
)
def test_timeout_and_process_failure_release_operation_lock(tmp_path, code, state):
    from xrserver.sessions import SessionManager
    from xrserver.config import Config

    worker = tmp_path / "exit.py"
    worker.write_text(code)
    manager = SessionManager(
        Config(
            state_dir=str(tmp_path),
            script=str(worker),
            bash=sys.executable,
            session_timeout=1,
        )
    )
    try:
        first = manager.start("users", "owner")
        deadline = time.monotonic() + 5
        while manager.active_id and time.monotonic() < deadline:
            time.sleep(0.03)
        assert manager.get(first["id"], "owner")["state"] == state
        assert manager.active_id is None
        second = manager.start("groups", "owner")
        assert second["id"] != first["id"]
    finally:
        manager.close()


@pytest.mark.parametrize("exit_code", [0, 7])
def test_remote_configuration_restart_is_scheduled_after_process_exit(
    tmp_path, exit_code
):
    from xrserver.sessions import SessionManager
    from xrserver.config import Config

    worker = tmp_path / "restart.py"
    worker.write_text(
        "import os,pathlib\n(pathlib.Path(os.environ['XR_REMOTE_DIR'])/'restart-web').touch()\nraise SystemExit("
        + str(exit_code)
        + ")\n"
    )
    scheduled = []
    manager = SessionManager(
        Config(state_dir=str(tmp_path), script=str(worker), bash=sys.executable),
        restart_scheduler=lambda sid: scheduled.append(sid),
    )
    try:
        session = manager.start("control", "owner")
        deadline = time.monotonic() + 5
        while not scheduled and time.monotonic() < deadline:
            time.sleep(0.02)
        assert scheduled == [session["id"]]
        assert manager.active_id is None
    finally:
        manager.close()


def test_remote_bot_stop_is_deferred_until_manager_finishes(tmp_path):
    from xrserver.sessions import SessionManager
    from xrserver.config import Config

    worker = tmp_path / "stop.py"
    worker.write_text(
        "import os,pathlib\n(pathlib.Path(os.environ['XR_REMOTE_DIR'])/'stop-telegram').touch()\n"
    )
    stopped = []
    manager = SessionManager(
        Config(state_dir=str(tmp_path), script=str(worker), bash=sys.executable),
        telegram_stopper=lambda sid: stopped.append(sid),
    )
    try:
        session = manager.start("control", "owner")
        deadline = time.monotonic() + 5
        while not stopped and time.monotonic() < deadline:
            time.sleep(0.02)
        assert stopped == [session["id"]]
        assert manager.get(session["id"], "owner")["state"] == "completed"
    finally:
        manager.close()
