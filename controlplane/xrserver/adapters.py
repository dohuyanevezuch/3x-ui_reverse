"""Preserve subscription nodes and account metadata while attaching resolved rules."""

import base64
import copy
import ipaddress
import json
import time
import uuid

import yaml

from .catalog import BLOCKED_RU_CATEGORIES, ESSENTIALS, RUNET, SERVICES

PRIVATE = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "100.64.0.0/10",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
]


def unique(values):
    return list(dict.fromkeys(values))


def domain(value):
    return value if ":" in value else "domain:" + value.removeprefix("*.")


def rules_for(policy, lists):
    preset = policy.get("preset", "blocked-both")
    selected = set(policy.get("services", []))
    if preset == "essentials":
        selected.update(ESSENTIALS)
    direct = set(policy.get("direct_services", []))
    selected -= direct
    result = {
        "proxy_domains": [domain(v) for v in policy.get("domains", [])],
        "proxy_ips": list(policy.get("ips", [])),
        "direct_domains": [domain(v) for v in policy.get("direct_domains", [])],
        "direct_ips": list(PRIVATE) + list(policy.get("direct_ips", [])),
        "packages": [],
        "processes": [],
        "default": "proxy" if preset == "all-vpn" else "direct",
        "missing": [],
    }
    for service in SERVICES:
        side = (
            "direct"
            if service["id"] in direct
            else "proxy" if service["id"] in selected else None
        )
        if side:
            result[side + "_domains"].extend(service["domains"])
            result[side + "_ips"].extend(service["ips"])
        if side == "direct":
            result["packages"].extend(service["android_packages"])
            result["processes"].extend(service["process_names"])
    categories = set(policy.get("categories", []))
    if preset == "blocked-ru":
        categories.update(BLOCKED_RU_CATEGORIES)
    if preset == "blocked-both":
        categories.update(
            [
                "inside",
                "telegram",
                "meta",
                "discord",
                "service-telegram",
                "service-google_ai",
            ]
        )
    for service in selected:
        mapped = {"instagram": "meta", "facebook": "meta", "x": "twitter"}.get(
            service, service
        )
        if "service-" + mapped in lists:
            categories.add("service-" + mapped)
    for category in sorted(categories):
        cached = lists.get(category, {})
        result["proxy_domains"].extend(cached.get("domains", []))
        result["proxy_ips"].extend(cached.get("ips", []))
        if not cached.get("domains") and not cached.get("ips"):
            result["missing"].append(category)
    # Explicit bypass has precedence in every adapter, including metadata profiles.
    direct_rules = set(result["direct_domains"])
    suffixes = {v[7:] for v in direct_rules if v.startswith("domain:")}
    suffix_matches = tuple("." + value for value in suffixes)
    proxy_domains = []
    for value in result["proxy_domains"]:
        if value in direct_rules:
            continue
        if value.startswith(("domain:", "full:")):
            hostname = value.partition(":")[2]
            if hostname in suffixes or hostname.endswith(suffix_matches):
                continue
        proxy_domains.append(value)
    result["proxy_domains"] = proxy_domains
    result["proxy_ips"] = [
        v for v in result["proxy_ips"] if v not in result["direct_ips"]
    ]
    for key in (
        "proxy_domains",
        "proxy_ips",
        "direct_domains",
        "direct_ips",
        "packages",
        "processes",
    ):
        result[key] = unique(result[key])
    return result


def happ_profile(rules):
    # Avoid dependency on a client's bundled geodata by inlining cached lists.
    supported = lambda values: [v for v in values if not v.startswith("ext:")]
    return {
        "Name": "3x-ui_reverse",
        "GlobalProxy": "true" if rules["default"] == "proxy" else "false",
        "RouteOrder": "block-direct-proxy",
        "DomainStrategy": "IPIfNonMatch",
        "Geoipurl": RUNET + "geoip.dat",
        "Geositeurl": RUNET + "geosite.dat",
        "LastUpdated": str(int(time.time())),
        "FakeDNS": "false",
        "BlockSites": [],
        "BlockIp": [],
        "DirectSites": supported(rules["direct_domains"]),
        "DirectIp": rules["direct_ips"],
        "ProxySites": supported(rules["proxy_domains"]),
        "ProxyIp": rules["proxy_ips"],
    }


def profile_link(profile):
    return (
        "happ://routing/onadd/"
        + base64.b64encode(
            json.dumps(profile, ensure_ascii=False, separators=(",", ":")).encode()
        ).decode()
    )


def xray_rules(document, rules):
    doc = copy.deepcopy(document)
    outbounds = doc.get("outbounds")
    if not isinstance(outbounds, list) or not outbounds:
        raise ValueError("В JSON-подписке отсутствуют outbounds")
    direct = next(
        (
            o.get("tag")
            for o in outbounds
            if o.get("protocol") == "freedom" and o.get("tag")
        ),
        None,
    )
    if not direct:
        existing = {o.get("tag") for o in outbounds}
        direct = "xr-direct"
        while direct in existing:
            direct += "-1"
        # Conventional direct is desirable for clients and human readability.
        if "direct" not in existing:
            direct = "direct"
        outbounds.append({"tag": direct, "protocol": "freedom", "settings": {}})
    proxy = next(
        (
            o
            for o in outbounds
            if o.get("protocol") not in ("freedom", "blackhole", "dns", "loopback")
        ),
        None,
    )
    if proxy is None:
        raise ValueError("В JSON-подписке отсутствует proxy outbound")
    if not proxy.get("tag"):
        proxy["tag"] = "xr-proxy"
    routing = doc.setdefault("routing", {})
    previous = routing.get("rules", [])
    generated = []
    for side, tag in (("direct", direct), ("proxy", proxy["tag"])):
        if rules[side + "_domains"]:
            generated.append(
                {
                    "type": "field",
                    "domain": rules[side + "_domains"],
                    "outboundTag": tag,
                }
            )
        if rules[side + "_ips"]:
            generated.append(
                {"type": "field", "ip": rules[side + "_ips"], "outboundTag": tag}
            )
    generated.append(
        {
            "type": "field",
            "network": "tcp,udp",
            "outboundTag": direct if rules["default"] == "direct" else proxy["tag"],
        }
    )
    routing.update(domainStrategy="IPIfNonMatch", rules=generated + previous)
    return doc


def v2raytun_profile(rules):
    # v2RayTun's routing header carries its exported Xray RoutingObject.
    document = {
        "outbounds": [
            {"tag": "proxy", "protocol": "vless"},
            {"tag": "direct", "protocol": "freedom"},
        ]
    }
    routing = xray_rules(document, rules)["routing"]
    profile_id = uuid.uuid5(uuid.NAMESPACE_URL, "3x-ui_reverse/routing")
    routing.update(
        name="3x-ui_reverse", id=str(profile_id), domainMatcher="hybrid", balancers=[]
    )
    for index, rule in enumerate(routing["rules"]):
        rule["id"] = str(uuid.uuid5(profile_id, str(index)))
        rule["__name__"] = "3x-ui_reverse " + rule["outboundTag"]
    return base64.b64encode(
        json.dumps(routing, separators=(",", ":")).encode()
    ).decode()


def clash_rule(value, target):
    if value.startswith("ext:"):
        return None
    for prefix, kind in (
        ("domain:", "DOMAIN-SUFFIX"),
        ("full:", "DOMAIN"),
        ("keyword:", "DOMAIN-KEYWORD"),
        ("regexp:", "DOMAIN-REGEX"),
        ("geosite:", "GEOSITE"),
    ):
        if value.startswith(prefix):
            return f"{kind},{value[len(prefix):]},{target}"
    if value.startswith("geoip:"):
        return f"GEOIP,{value[6:]},{target},no-resolve"
    network = ipaddress.ip_network(value, strict=False)
    return f"{'IP-CIDR6' if network.version == 6 else 'IP-CIDR'},{network},{target},no-resolve"


def mihomo_rules(document, rules, android):
    if not isinstance(document, dict) or not (
        document.get("proxies") or document.get("proxy-providers")
    ):
        raise ValueError("В Mihomo-подписке отсутствуют узлы")
    doc = copy.deepcopy(document)
    groups = doc.get("proxy-groups") or []
    proxies = doc.get("proxies") or []
    target = next((g.get("name") for g in groups if g.get("name")), None) or next(
        (p.get("name") for p in proxies if p.get("name")), None
    )
    if not target:
        raise ValueError("В Mihomo-подписке отсутствует группа выбора")
    generated = []
    for process in rules["processes"] + (rules["packages"] if android else []):
        generated.append(f"PROCESS-NAME,{process},DIRECT")
    for side, outbound in (("direct", "DIRECT"), ("proxy", target)):
        generated.extend(
            value
            for v in rules[side + "_domains"] + rules[side + "_ips"]
            if (value := clash_rule(v, outbound))
        )
    # A selected policy replaces source routing; nodes/providers/groups survive.
    doc["rules"] = generated + [
        "MATCH," + ("DIRECT" if rules["default"] == "direct" else target)
    ]
    doc["find-process-mode"] = "always"
    if any(
        v.startswith(("geosite:", "geoip:"))
        for side in ("proxy", "direct")
        for key in ("domains", "ips")
        for v in rules[side + "_" + key]
    ):
        doc["geodata-mode"] = True
        doc["geox-url"] = {
            **doc.get("geox-url", {}),
            "geoip": RUNET + "geoip.dat",
            "geosite": RUNET + "geosite.dat",
        }
    return doc


def adapt_subscription(
    body, headers, format, policy, user_agent, lists, platform_hint=""
):
    headers = {key.lower(): value for key, value in headers.items()}
    if "text/html" in headers.get("content-type", "").lower():
        return body, headers
    rules = rules_for(policy, lists)
    ua = user_agent.lower()
    platform = policy.get("platform", "auto")
    hint = platform_hint.lower().strip()
    if platform == "auto" and hint in (
        "android",
        "ios",
        "ipados",
        "iphone",
        "ipad",
        "windows",
        "macos",
        "linux",
        "desktop",
    ):
        platform = (
            "android"
            if hint == "android"
            else "ios" if hint in ("ios", "ipados", "iphone", "ipad") else "desktop"
        )
    ios = platform == "ios" or (
        platform == "auto" and any(v in ua for v in ("ios", "iphone", "ipad"))
    )
    android = not ios and (
        platform == "android" or (platform == "auto" and "android" in ua)
    )
    headers["x-xr-policy"] = policy.get("preset", "blocked-both")
    if any(
        v.startswith("ext:")
        for side in ("proxy", "direct")
        for v in rules[side + "_domains"]
    ):
        headers["x-xr-routing-warning"] = "external-geodata-required"
    if rules["missing"]:
        headers["x-xr-lists-missing"] = ",".join(rules["missing"])
    if android or ios:
        for key in list(headers):
            if key.startswith("per-app-proxy"):
                del headers[key]
    if android:
        if "happ" in ua:
            headers.update(
                {
                    "per-app-proxy-mode": "bypass" if rules["packages"] else "off",
                    "per-app-proxy-list-set": ",".join(rules["packages"]),
                }
            )
        elif "incy" in ua:
            headers.update(
                {
                    "per-app-proxy-enable": "1" if rules["packages"] else "0",
                    "per-app-proxy-mode": "bypass",
                    "per-app-proxy-list": ",".join(rules["packages"]),
                }
            )
    if "happ" in ua or "incy" in ua:
        headers["routing-enable"] = "1"
    if format == "xray" or (format == "links" and "v2raytun" in ua):
        rules = copy.deepcopy(rules)
        for side in ("direct", "proxy"):
            special = "geosite:ru-available-only-inside"
            if special in rules[side + "_domains"]:
                rules[side + "_domains"].remove(special)
                cached = lists.get("ru-only", {})
                rules[side + "_domains"].extend(cached.get("domains", []))
                rules[side + "_ips"].extend(cached.get("ips", []))
                if not cached.get("domains") and not cached.get("ips"):
                    headers["x-xr-routing-warning"] = ",".join(
                        filter(
                            None,
                            (
                                headers.get("x-xr-routing-warning"),
                                "runet-ru-only-list-missing",
                            ),
                        )
                    )
    if format == "xray":
        data = json.loads(body)
        data = (
            [xray_rules(doc, rules) for doc in data]
            if isinstance(data, list)
            else xray_rules(data, rules)
        )
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        headers["content-type"] = "application/json; charset=utf-8"
    elif format == "mihomo":
        body = yaml.safe_dump(
            mihomo_rules(yaml.safe_load(body), rules, android),
            allow_unicode=True,
            sort_keys=False,
        ).encode()
        headers["content-type"] = "text/yaml; charset=utf-8"
    else:
        # Link subscriptions stay byte-for-byte intact (including base64 bodies).
        native_tun = "v2raytun" in ua
        link = (
            v2raytun_profile(rules) if native_tun else profile_link(happ_profile(rules))
        )
        if len(link) <= 7000:
            headers["routing"] = link
        else:
            # Happ/INCY accept full routing links in subscription bodies. Keep
            # every original node and preserve base64 wrapping when present.
            headers.pop("routing", None)
            encoded = False
            original = body
            if b"://" not in body:
                try:
                    candidate = base64.b64decode(b"".join(body.split()), validate=True)
                    if b"://" in candidate:
                        original, encoded = candidate, True
                except ValueError:
                    pass
            marker = "#routing: " + link if native_tun else link
            if native_tun:
                payload = marker.encode() + b"\n" + original
            else:
                payload = original.rstrip(b"\r\n") + b"\n" + marker.encode() + b"\n"
            body = base64.b64encode(payload) if encoded else payload
            headers["x-xr-routing-delivery"] = "subscription-body"
    return body, headers
