// Isolated browser fixture. No test records are bundled into the production app.
import { chromium } from "@playwright/test";
import { createServer } from "node:http";
import { readFile, mkdir } from "node:fs/promises";
import { resolve, extname, sep } from "node:path";
import assert from "node:assert/strict";

const root = resolve("dist");
const base = "/qa-random-path/";
const policy = {
  preset: "blocked-both",
  services: [],
  direct_services: [],
  categories: [],
  domains: [],
  ips: [],
  direct_domains: [],
  direct_ips: [],
  platform: "auto",
};
const catalog = {
  presets: [
    {
      id: "blocked-ru",
      label: "Заблокированное в РФ",
      description: "Через VPN — ресурсы, недоступные из России.",
    },
    {
      id: "blocked-both",
      label: "Блокировки с двух сторон",
      description:
        "Ресурсы, заблокированные в РФ или ограничивающие доступ из России.",
    },
    {
      id: "essentials",
      label: "Только необходимое",
      description: "Основные сервисы для работы и общения.",
    },
    {
      id: "all-vpn",
      label: "Весь трафик через VPN",
      description: "Все внешние соединения через VPN.",
      dangerous: true,
    },
    {
      id: "custom",
      label: "Свой профиль",
      description: "Выберите категории, компании и адреса самостоятельно.",
    },
  ],
  services: [
    "Google",
    "Telegram",
    "YouTube",
    "Meta",
    "Microsoft",
    "Spotify",
    "GitHub",
    "Discord",
    "Netflix",
  ].map((name, i) => ({
    id: name.toLowerCase(),
    name,
    category: i < 3 ? "Общение и видео" : "Работа и сервисы",
    domains: [`${name.toLowerCase()}.com`],
    ips: [],
    android_packages: i < 3 ? [`com.${name.toLowerCase()}`] : [],
    process_names: [],
  })),
  categories: [
    {
      id: "blocked",
      label: "Заблокированные ресурсы",
      description: "Списки сообщества itdoginfo",
      source: "itdoginfo",
    },
    {
      id: "ru-excluded",
      label: "Ограничения для России",
      description: "Ресурсы с географическими ограничениями",
      source: "runetfreedom",
    },
  ],
  clients: [
    {
      id: "happ",
      name: "Happ",
      platforms: ["android", "ios"],
      capabilities: ["Правила доменов и IP"],
      limitations: ["Поддержка зависит от версии клиента"],
    },
  ],
};
let loggedIn = false;
let stored = null;
let currentSession = null;
let pdfReady = false;
const answers = [];
const writes = [];
const dialogs = [
  {
    id: "d1",
    cmd: "menu",
    title: "Пользователи",
    text: "Выберите действие",
    items: [
      "#a",
      "УПРАВЛЕНИЕ",
      "one",
      "Проверить пользователя",
      "danger",
      "{red}Весь трафик через VPN{/}",
    ],
    cancel: "Назад",
  },
  {
    id: "d2",
    cmd: "check",
    title: "Подключения",
    text: "Отметьте inbound-ы",
    items: ["1", "VLESS :443", "ON", "2", "Trojan :8443", "OFF"],
  },
  {
    id: "d3",
    cmd: "radio",
    title: "Режим",
    text: "Выберите режим",
    items: ["safe", "Обычный", "ON", "other", "Другой", "OFF"],
  },
  {
    id: "d4",
    cmd: "input",
    title: "Имя пользователя",
    text: "Укажите имя",
    default: "user-one",
  },
  {
    id: "d5",
    cmd: "edit",
    title: "Конфигурация",
    text: "Измените файл",
    default: "server: localhost\nport: 443",
  },
  {
    id: "d6",
    cmd: "yesno",
    title: "Подтверждение",
    text: "Сохранить изменения?",
    yes: "Сохранить",
    no: "Отмена",
    defaultno: true,
  },
  {
    id: "d7",
    cmd: "text",
    title: "Результат",
    text: "{green}Успешно{/}\n<script>not executable</script>",
  },
  { id: "d8", cmd: "msg", title: "Готово", text: "Настройки сохранены." },
];
const responsePolicy = (scope, target) => ({
  scope,
  target,
  policy: stored,
  resolved: stored || policy,
  source: { scope: stored ? scope : "global", target: stored ? target : "" },
});
const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  if (url.pathname.startsWith(`${base}api/`)) {
    let body = "";
    for await (const chunk of req) body += chunk;
    const data = body ? JSON.parse(body) : {};
    const path = url.pathname.slice(`${base}api/`.length);
    res.setHeader("Content-Type", "application/json");
    const json = (value, status = 200) => {
      res.statusCode = status;
      res.end(JSON.stringify(value));
    };
    if (path === "auth/login") {
      assert.equal(data.password, "fixture-password");
      loggedIn = true;
      return json({ csrf: "qa-csrf" });
    }
    if (!loggedIn) return json({ detail: "Unauthorized" }, 401);
    if (req.method !== "GET")
      assert.equal(req.headers["x-csrf-token"], "qa-csrf");
    if (path === "auth/session") return json({ csrf: "qa-csrf" });
    if (path === "auth/logout") {
      loggedIn = false;
      return json({ ok: true });
    }
    if (path === "catalog") return json(catalog);
    if (path === "downloads/panel.pdf") {
      if (!pdfReady) return json({ detail: "PDF not found" }, 404);
      res.setHeader("Content-Type", "application/pdf");
      return res.end("%PDF-1.4\n%%EOF");
    }
    if (path === "entities")
      return json({
        users: [
          {
            email: "alex@example.com",
            group: "Основная",
            enable: true,
            up: 1073741824,
            down: 2147483648,
            inboundIds: [1],
            subId: "fixture-sub-id",
          },
        ],
        groups: [{ name: "Основная", members: 1 }],
        inbounds: [
          {
            id: 1,
            remark: "VLESS Reality",
            protocol: "vless",
            port: 443,
            enable: true,
          },
        ],
      });
    if (path === "overview")
      return json({
        users: 1,
        groups: 1,
        inbounds: 1,
        stats: {},
        policy: stored || policy,
        catalog_status: {},
        active_session: null,
      });
    if (path === "policies") {
      const scope = url.searchParams.get("scope"),
        target = url.searchParams.get("target");
      if (req.method === "PUT") {
        writes.push(data);
        if (data.preset === "all-vpn") {
          assert.equal(data.confirm_all, true);
          assert.equal(data.confirm_phrase, "ВЕСЬ ТРАФИК");
        }
        stored = data;
      }
      if (req.method === "DELETE") stored = null;
      return json(responsePolicy(scope, target));
    }
    if (path === "sessions" && req.method === "POST") {
      currentSession = {
        id: "qa-session",
        state: "waiting",
        dialog: dialogs[0],
        output: "",
      };
      return json(currentSession);
    }
    if (path === "sessions/qa-session/answer") {
      assert.equal(data.dialog_id, currentSession.dialog.id);
      answers.push(data);
      const next =
        data.rc === 1
          ? null
          : dialogs[dialogs.findIndex((d) => d.id === data.dialog_id) + 1];
      currentSession = {
        ...currentSession,
        state: next ? "waiting" : "completed",
        dialog: next || null,
        output: next ? "" : "Операция выполнена",
      };
      return json(currentSession);
    }
    if (path === "sessions/qa-session") {
      if (req.method === "DELETE")
        currentSession = {
          ...currentSession,
          state: "cancelled",
          dialog: null,
        };
      return json(currentSession);
    }
    return json({ detail: "Not found" }, 404);
  }
  const pathname = url.pathname.startsWith(base)
    ? url.pathname.slice(base.length)
    : "";
  const file = resolve(root, pathname || "index.html");
  if (file !== root && !file.startsWith(`${root}${sep}`)) {
    res.statusCode = 403;
    return res.end();
  }
  try {
    const bytes = await readFile(file);
    res.setHeader(
      "Content-Type",
      {
        ".html": "text/html",
        ".js": "text/javascript",
        ".css": "text/css",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
      }[extname(file)] || "application/octet-stream",
    );
    res.end(bytes);
  } catch {
    res.statusCode = 404;
    res.end("Not found");
  }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const port = server.address().port;
let browser;
try {
  browser = await chromium.launch({
    executablePath:
      process.env.PLAYWRIGHT_EXECUTABLE_PATH ||
      "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    headless: true,
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await mkdir(".qa", { recursive: true });
  await page.goto(`http://127.0.0.1:${port}${base}`);
  await page.getByLabel("Пароль администратора").fill("fixture-password");
  await page.screenshot({ path: ".qa/login-desktop.png", fullPage: true });
  await page.getByRole("button", { name: "Войти в панель" }).click();
  await page.getByRole("heading", { name: "Обзор сервера" }).waitFor();
  await page
    .getByRole("heading", { name: "Блокировки с двух сторон" })
    .waitFor();
  await page.screenshot({ path: ".qa/overview-desktop.png", fullPage: true });
  await page
    .getByRole("button", { name: "Маршрутизация", exact: true })
    .click();
  await page.getByRole("heading", { name: "Режим маршрутизации" }).waitFor();
  await page.screenshot({ path: ".qa/routing-desktop.png", fullPage: true });
  await page
    .getByRole("button", {
      name: "Весь трафик через VPN Все внешние соединения через VPN. Двойное подтверждение",
    })
    .click();
  await page.getByRole("button", { name: "Сохранить профиль" }).click();
  await page.getByRole("button", { name: "Понимаю, продолжить" }).click();
  assert.equal(writes.length, 0);
  await page.getByLabel("Для подтверждения введите").fill("ВЕСЬ ТРАФИК");
  await page
    .getByRole("button", { name: "Применить ко всему трафику" })
    .click();
  await page
    .getByRole("status")
    .filter({ hasText: "Профиль сохранён" })
    .waitFor();
  assert.equal(writes.length, 1);
  await page.getByRole("combobox", { name: "Область профиля" }).click();
  await page.getByRole("option", { name: "Группа", exact: true }).click();
  await page.getByRole("combobox", { name: "Группа", exact: true }).click();
  await page.getByRole("option", { name: "Основная" }).click();
  await page.getByRole("heading", { name: "Режим маршрутизации" }).waitFor();
  await page
    .getByRole("button", {
      name: "Свой профиль Выберите категории, компании и адреса самостоятельно.",
    })
    .click();
  await page.getByText("Google", { exact: true }).click();
  await page.getByRole("tab", { name: /Напрямую/ }).click();
  await page.getByText("Telegram", { exact: true }).click();
  await page.getByRole("combobox", { name: "Платформа" }).click();
  await page.getByRole("option", { name: "Компьютер" }).click();
  await page.getByRole("button", { name: "Сохранить профиль" }).click();
  await page
    .getByRole("status")
    .filter({ hasText: "Профиль сохранён" })
    .waitFor();
  assert.deepEqual(writes[1].services, ["google"]);
  assert.deepEqual(writes[1].direct_services, ["telegram"]);
  assert.equal(writes[1].platform, "desktop");
  for (const width of [768, 390]) {
    await page.setViewportSize({ width, height: 950 });
    await page.waitForTimeout(250);
    await page.screenshot({ path: `.qa/routing-${width}.png`, fullPage: true });
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth,
      ),
      false,
      `Horizontal overflow at ${width}`,
    );
  }
  await page.getByRole("button", { name: "Открыть навигацию" }).click();
  await page.getByRole("button", { name: "Пользователи", exact: true }).click();
  await page.getByRole("dialog").waitFor();
  assert.ok(await page.locator(".danger-option").count());
  await page
    .getByRole("button", { name: "Проверить пользователя", exact: true })
    .click();
  await page.getByText("Trojan :8443", { exact: true }).click();
  await page.getByRole("button", { name: "Продолжить", exact: true }).click();
  await page.getByText("Другой", { exact: true }).click();
  await page.getByRole("button", { name: "Продолжить", exact: true }).click();
  await page.getByLabel("Укажите имя").fill("new-name");
  await page.getByRole("button", { name: "Продолжить", exact: true }).click();
  await page.getByLabel("Измените файл").fill("server: edited");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await page
    .getByText("<script>not executable</script>", { exact: false })
    .waitFor();
  await page.getByRole("button", { name: "Продолжить", exact: true }).click();
  await page.getByRole("button", { name: "Продолжить", exact: true }).click();
  await page
    .getByRole("button", { name: "Закрыть", exact: true })
    .first()
    .click();
  assert.deepEqual(
    answers.map((x) => [x.rc, x.value]),
    [
      [0, "one"],
      [0, "1\n2"],
      [0, "other"],
      [0, "new-name"],
      [0, "server: edited"],
      [0, ""],
      [0, ""],
      [0, ""],
    ],
  );
  assert.deepEqual(errors, []);
  await page.screenshot({ path: ".qa/users-mobile.png", fullPage: true });
  await page.getByRole("button", { name: "Менеджер", exact: true }).click();
  await page.getByRole("button", { name: "Назад", exact: true }).click();
  assert.equal(answers.at(-1).rc, 1);
  await page
    .getByRole("button", { name: "Закрыть", exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "Менеджер", exact: true }).click();
  await page.getByRole("dialog").waitFor();
  currentSession = {
    ...currentSession,
    state: "running",
    dialog: {
      id: "gauge",
      cmd: "gauge",
      title: "Обновление",
      phases: ["Подготовка", "Применение"],
      states: ["done", "running"],
      pct: 55,
    },
  };
  await page.getByText("55%", { exact: true }).waitFor();
  currentSession = {
    ...currentSession,
    state: "timed_out",
    dialog: null,
    error: "Истекло время ожидания",
  };
  await page
    .getByRole("heading", { name: "Операция завершилась с ошибкой" })
    .waitFor();
  await page
    .getByRole("button", { name: "Закрыть", exact: true })
    .first()
    .click();
  await page.getByRole("button", { name: "Открыть навигацию" }).click();
  await page.getByRole("button", { name: "Система", exact: true }).click();
  await page
    .getByRole("button", { name: "Остановить и закрыть", exact: true })
    .click();
  assert.equal(currentSession.state, "cancelled");
  await page.getByRole("button", { name: "Скачать PDF", exact: true }).click();
  await page
    .getByRole("alert")
    .filter({ hasText: "PDF ещё не создан" })
    .waitFor();
  pdfReady = true;
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать PDF", exact: true }).click();
  assert.equal((await downloaded).suggestedFilename(), "3x-ui-parameters.pdf");
  assert.deepEqual(errors, []);
  console.log(
    "PASS: random runtime path, login+CSRF, scopes, desktop platform save, custom services, double all-vpn confirmation, eight native dialogs, cancel rc1, progress, timed_out, session DELETE, PDF 404/download, 1440/768/390 layouts, no horizontal overflow or browser errors.",
  );
} finally {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
}
