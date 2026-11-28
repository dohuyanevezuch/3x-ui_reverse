"""Curated service facts and community list cache; updates preserve last good data."""

import hashlib
import ipaddress
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

ITDOG = "https://raw.githubusercontent.com/itdoginfo/allow-domains/main/"
RUNET = (
    "https://github.com/runetfreedom/russia-v2ray-rules-dat/releases/latest/download/"
)
RU_ONLY_SOURCE = {"id": "ru-only", "source": ITDOG + "Russia/outside-raw.lst"}
PRESETS = [
    {
        "id": "blocked-ru",
        "label": "Заблокированное в РФ",
        "description": "VPN для ресурсов, заблокированных внутри России",
        "dangerous": False,
    },
    {
        "id": "blocked-both",
        "label": "Блокировки с обеих сторон",
        "description": "Блокировки в РФ и зарубежные сайты, блокирующие российские IP",
        "dangerous": False,
    },
    {
        "id": "essentials",
        "label": "Необходимое",
        "description": "VPN для выбранных основных сервисов",
        "dangerous": False,
    },
    {
        "id": "all-vpn",
        "label": "Весь трафик",
        "description": "Весь внешний трафик через VPN, кроме явных исключений",
        "dangerous": True,
    },
    {
        "id": "custom",
        "label": "Конструктор",
        "description": "Категории сообщества и отдельные сервисы",
        "dangerous": False,
    },
]
CATEGORIES = [
    {
        "id": "inside",
        "label": "Все блокировки для пользователей в РФ",
        "description": "Общий список, включая GeoBlock",
        "source": ITDOG + "Russia/inside-raw.lst",
    },
    {
        "id": "block",
        "label": "Блокировки в РФ",
        "description": "Категория Block сообщества",
        "source": ITDOG + "Categories/block.lst",
    },
    {
        "id": "geoblock",
        "label": "Зарубежные блокировки российских IP",
        "description": "Категория GeoBlock сообщества",
        "source": ITDOG + "Categories/geoblock.lst",
    },
    {
        "id": "news",
        "label": "Новости",
        "description": "Категория News сообщества",
        "source": ITDOG + "Categories/news.lst",
    },
    {
        "id": "anime",
        "label": "Аниме",
        "description": "Категория Anime сообщества",
        "source": ITDOG + "Categories/anime.lst",
    },
    {
        "id": "porn",
        "label": "Для взрослых",
        "description": "Категория Porn сообщества",
        "source": ITDOG + "Categories/porn.lst",
    },
    *[
        {
            "id": "service-" + key,
            "label": label,
            "description": "Домены сервиса из сообщества",
            "source": ITDOG + "Services/" + key + ".lst",
        }
        for key, label in [
            ("hdrezka", "HDRezka"),
            ("meta", "Meta"),
            ("tiktok", "TikTok"),
            ("twitter", "Twitter / X"),
            ("youtube", "YouTube"),
            ("discord", "Discord"),
            ("telegram", "Telegram"),
            ("google_ai", "Google AI"),
        ]
    ],
    {
        "id": "telegram",
        "label": "Telegram IP",
        "description": "Подсети Telegram",
        "source": ITDOG + "Subnets/IPv4/telegram.lst",
    },
    {
        "id": "meta",
        "label": "Meta IP",
        "description": "Подсети Meta",
        "source": ITDOG + "Subnets/IPv4/meta.lst",
    },
    {
        "id": "discord",
        "label": "Discord IP",
        "description": "Подсети Discord",
        "source": ITDOG + "Subnets/IPv4/discord.lst",
    },
]


def service(id, name, category, domains, packages=(), processes=(), ips=()):
    return {
        "id": id,
        "name": name,
        "category": category,
        "domains": ["domain:" + d for d in domains],
        "ips": list(ips),
        "android_packages": list(packages),
        "process_names": list(processes),
    }


SERVICES = [
    service(
        "youtube",
        "YouTube",
        "Видео",
        [
            "youtube.com",
            "youtu.be",
            "googlevideo.com",
            "ytimg.com",
            "youtubei.googleapis.com",
        ],
        ["com.google.android.youtube"],
        ["YouTube.exe"],
    ),
    service(
        "telegram",
        "Telegram",
        "Общение",
        ["telegram.org", "t.me", "telegram.me", "tdesktop.com"],
        ["org.telegram.messenger", "org.thunderdog.challegram"],
        ["Telegram.exe", "telegram-desktop"],
    ),
    service(
        "discord",
        "Discord",
        "Общение",
        [
            "discord.com",
            "discord.gg",
            "discordapp.com",
            "discordapp.net",
            "discord.media",
        ],
        ["com.discord"],
        ["Discord.exe", "Discord"],
    ),
    service(
        "whatsapp",
        "WhatsApp",
        "Общение",
        ["whatsapp.com", "whatsapp.net"],
        ["com.whatsapp", "com.whatsapp.w4b"],
        ["WhatsApp.exe"],
    ),
    service(
        "instagram",
        "Instagram",
        "Соцсети",
        ["instagram.com", "cdninstagram.com"],
        ["com.instagram.android"],
    ),
    service(
        "facebook",
        "Facebook",
        "Соцсети",
        ["facebook.com", "fbcdn.net", "fb.com"],
        ["com.facebook.katana", "com.facebook.orca"],
    ),
    service(
        "x",
        "X / Twitter",
        "Соцсети",
        ["x.com", "twitter.com", "t.co", "twimg.com"],
        ["com.twitter.android"],
    ),
    service(
        "openai",
        "OpenAI / ChatGPT",
        "ИИ",
        ["openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com"],
        ["com.openai.chatgpt"],
    ),
    service(
        "anthropic",
        "Claude",
        "ИИ",
        ["claude.ai", "anthropic.com"],
        ["com.anthropic.claude"],
    ),
    service(
        "google_ai",
        "Google AI / Gemini",
        "ИИ",
        [
            "gemini.google.com",
            "gemini.google",
            "generativelanguage.googleapis.com",
            "ai.google.dev",
            "aistudio.google.com",
            "notebooklm.google.com",
        ],
    ),
    service(
        "spotify",
        "Spotify",
        "Музыка",
        ["spotify.com", "scdn.co", "spotifycdn.com"],
        ["com.spotify.music"],
        ["Spotify.exe", "spotify"],
    ),
    service(
        "sber",
        "Сбер",
        "Банки",
        ["sberbank.ru", "sber.ru", "sberbank.com", "sberbank-online.ru"],
        ["ru.sberbankmobile"],
    ),
    service(
        "tbank",
        "Т-Банк",
        "Банки",
        ["tbank.ru", "tinkoff.ru", "tinkoffbank.ru"],
        ["com.idamob.tinkoff.android"],
    ),
    service(
        "alfa",
        "Альфа-Банк",
        "Банки",
        ["alfabank.ru", "alfabank.com"],
        ["ru.alfabank.mobile.android"],
    ),
    service(
        "vtb",
        "ВТБ",
        "Банки",
        ["vtb.ru", "vtb24.ru"],
        ["ru.vtb24.mobilebanking.android"],
    ),
    service(
        "gosuslugi",
        "Госуслуги",
        "Государство",
        ["gosuslugi.ru", "esia.gosuslugi.ru"],
        ["ru.rostel"],
    ),
    service(
        "yandex",
        "Яндекс (известные приложения)",
        "Российские сервисы",
        [
            "yandex.ru",
            "yandex.net",
            "ya.ru",
            "yandex.com",
            "yandex.by",
            "yandex.kz",
            "yastatic.net",
            "yandexcloud.net",
            "yandexcdn.net",
        ],
        [
            "ru.yandex.searchplugin",
            "ru.yandex.taxi",
            "ru.yandex.yandexmaps",
            "com.yandex.browser",
            "ru.yandex.mail",
            "ru.yandex.disk",
            "ru.yandex.music",
            "ru.beru.android",
            "ru.yandex.yandexnavi",
        ],
    ),
    service(
        "vk",
        "ВКонтакте",
        "Российские сервисы",
        ["vk.com", "vk.ru", "vkuseraudio.net", "vkuserlive.net"],
        ["com.vkontakte.android"],
    ),
    service(
        "ozon",
        "Ozon",
        "Покупки",
        ["ozon.ru", "ozonusercontent.com"],
        ["ru.ozon.app.android"],
    ),
    service(
        "wildberries",
        "Wildberries",
        "Покупки",
        ["wildberries.ru", "wb.ru", "wbbasket.ru"],
        ["com.wildberries.ru"],
    ),
]
DEFAULT_DIRECT = [
    "sber",
    "tbank",
    "alfa",
    "vtb",
    "gosuslugi",
    "yandex",
    "vk",
    "ozon",
    "wildberries",
]
ESSENTIALS = ["youtube", "telegram", "instagram", "openai", "anthropic", "google_ai"]
BLOCKED_RU_CATEGORIES = [
    "block",
    "news",
    "anime",
    "porn",
    "service-hdrezka",
    "service-meta",
    "service-tiktok",
    "service-twitter",
    "service-youtube",
    "service-discord",
    "service-telegram",
    "telegram",
    "meta",
    "discord",
]
CLIENTS = [
    {
        "id": "happ",
        "name": "Happ",
        "platforms": ["android", "ios", "desktop"],
        "capabilities": ["routing", "android-app-bypass"],
        "limitations": "Исключения пакетов только Android; iOS использует домены и IP",
        "source": "https://github.com/HappDev/happ_su/blob/main/dev-docs/app-management.md",
    },
    {
        "id": "incy",
        "name": "INCY",
        "platforms": ["android", "ios", "desktop"],
        "capabilities": ["routing", "android-app-bypass"],
        "limitations": "Автонастройка per-app только Android; iOS использует домены и IP",
        "source": "https://docs.incy.cc/app-management/",
    },
    {
        "id": "mihomo",
        "name": "Mihomo / Clash Meta",
        "platforms": ["android", "desktop"],
        "capabilities": ["routing", "process-name"],
        "limitations": "Сопоставление процессов зависит от ОС и разрешений клиента",
    },
    {
        "id": "xray",
        "name": "Xray / v2RayTun / v2rayNG",
        "platforms": ["android", "ios", "desktop"],
        "capabilities": ["routing"],
        "limitations": "Поддержка заголовков подписки зависит от клиента; iOS без системного Per-App VPN",
    },
    {
        "id": "v2raytun",
        "name": "v2RayTun",
        "platforms": ["android", "ios"],
        "capabilities": ["xray-json", "routing-header"],
        "limitations": "Домены/IP через JSON и routing-заголовок; автоматический app bypass не подтверждён",
        "source": "https://docs.v2raytun.com/overview/supported-headers",
    },
    {
        "id": "flclashx",
        "name": "FlClashX",
        "platforms": ["android", "desktop"],
        "capabilities": ["mihomo-yaml", "process-name"],
        "limitations": "Нужен импорт Mihomo; определение процессов зависит от ОС",
    },
    {
        "id": "clashfest",
        "name": "ClashFest",
        "platforms": ["android", "desktop"],
        "capabilities": ["mihomo-yaml"],
        "limitations": "Совместимость конкретных версий и per-app требуют проверки на устройстве",
    },
    {
        "id": "karing",
        "name": "Karing",
        "platforms": ["android", "ios", "desktop"],
        "capabilities": ["link-subscription"],
        "limitations": "Автоматическая передача персональных правил sing-box не подтверждена; ссылки сохраняют узлы",
    },
]


def catalog():
    return {
        "presets": PRESETS,
        "services": SERVICES,
        "categories": CATEGORIES,
        "clients": CLIENTS,
    }


def parse_list(text):
    domains, ips = [], []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith(("!", "//")):
            continue
        pieces = line.split()
        if len(pieces) > 1 and pieces[0] in ("0.0.0.0", "127.0.0.1", "::"):
            line = pieces[1]
        else:
            line = pieces[0]
        try:
            ips.append(str(ipaddress.ip_network(line, strict=False)))
            continue
        except ValueError:
            pass
        domain = line.removeprefix("domain:").removeprefix("*.").strip(".").lower()
        if re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)+", domain):
            domains.append("domain:" + domain)
    return {"domains": list(dict.fromkeys(domains)), "ips": list(dict.fromkeys(ips))}


class ListCache:
    def __init__(self, state_dir, extra_sources=()):
        self.directory = Path(state_dir) / "control-lists"
        self.legacy_directory = Path(state_dir) / "routing-lists"
        self.lock = threading.RLock()
        self.errors = {}
        self.extra_sources = list(extra_sources)

    def load(self):
        result = {}
        for category in CATEGORIES + self.extra_sources:
            try:
                data = json.loads(
                    (self.directory / (category["id"] + ".json")).read_text(
                        encoding="utf-8"
                    )
                )
                if category["id"] in self.errors:
                    data["error"] = self.errors[category["id"]]
                result[category["id"]] = data
            except (OSError, ValueError):
                legacy = self.legacy_directory / (
                    hashlib.sha256(category["source"].encode()).hexdigest()[:16]
                    + ".txt"
                )
                try:
                    result[category["id"]] = {
                        **parse_list(legacy.read_text(encoding="utf-8")),
                        "updated": int(legacy.stat().st_mtime),
                        "source": category["source"],
                        "error": self.errors.get(category["id"]),
                    }
                except OSError:
                    result[category["id"]] = {
                        "domains": [],
                        "ips": [],
                        "updated": None,
                        "error": self.errors.get(
                            category["id"], "Список ещё не загружен"
                        ),
                    }
        return result

    def refresh(self):
        with self.lock:
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            statuses = {}
            for category in CATEGORIES + self.extra_sources:
                try:
                    request = urllib.request.Request(
                        category["source"],
                        headers={"User-Agent": "3x-ui_reverse/controlplane"},
                    )
                    with urllib.request.urlopen(request, timeout=20) as response:
                        raw = response.read((32 << 20) + 1)
                    if len(raw) > 32 << 20:
                        raise ValueError("Список слишком большой")
                    parsed = parse_list(raw.decode("utf-8"))
                    if not parsed["domains"] and not parsed["ips"]:
                        raise ValueError("Список пуст")
                    parsed.update(updated=int(time.time()), source=category["source"])
                    path = self.directory / (category["id"] + ".json")
                    temp = path.with_suffix(".tmp")
                    temp.write_text(json.dumps(parsed), encoding="utf-8")
                    os.chmod(temp, 0o600)
                    os.replace(temp, path)
                    statuses[category["id"]] = "ok"
                    self.errors.pop(category["id"], None)
                except (OSError, ValueError) as error:
                    statuses[category["id"]] = str(error)
                    self.errors[category["id"]] = str(error)
            return statuses
