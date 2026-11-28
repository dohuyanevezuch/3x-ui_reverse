import { useEffect, useState } from "react";
import {
  ArrowDownRight,
  ArrowRight,
  Check,
  CircleCheck,
  CornerDownRight,
  Globe2,
  LoaderCircle,
  Route,
  Save,
  Search,
  ShieldCheck,
  Smartphone,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { api } from "@/lib/api";
import type { Catalog, Entities, Policy, PolicyResponse } from "@/lib/types";

const emptyPolicy: Policy = {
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
const presetIcons = [
  ShieldCheck,
  Globe2,
  Route,
  TriangleAlert,
  CornerDownRight,
];
const scopeNames: Record<string, string> = {
  global: "Общий профиль",
  group: "Группа",
  user: "Пользователь",
};
const capabilityLabels: Record<string, string> = {
  routing: "Правила маршрутизации",
  "android-app-bypass": "Исключения приложений Android",
  "process-name": "Правила по процессам",
  "xray-json": "Профили Xray JSON",
  "mihomo-yaml": "Профили Mihomo",
  "link-subscription": "Подписка со ссылками",
  android: "Android",
  ios: "iOS",
  desktop: "Компьютер",
};
const sourceName = (source: PolicyResponse["source"]) =>
  source.scope === "global"
    ? "общий профиль"
    : `${source.scope === "group" ? "группа" : "пользователь"} «${source.target}»`;
const listValue = (value: unknown): string =>
  Array.isArray(value)
    ? value.map((item) => capabilityLabels[item] || item).join(" · ")
    : typeof value === "object" && value
      ? Object.entries(value)
          .filter(([, v]) => v)
          .map(([k, v]) => (typeof v === "boolean" ? k : `${k}: ${String(v)}`))
          .join(" · ")
      : String(value || "");

export function Routing({
  catalog,
  entities,
}: {
  catalog: Catalog;
  entities: Entities;
}) {
  const [scope, setScope] = useState("global");
  const [target, setTarget] = useState("");
  const [data, setData] = useState<PolicyResponse | null>(null);
  const [policy, setPolicy] = useState<Policy>(emptyPolicy);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState("vpn");
  const [confirm, setConfirm] = useState(0);
  const [phrase, setPhrase] = useState("");
  const query = `policies?scope=${scope}&target=${encodeURIComponent(target)}`;
  const targets =
    scope === "user"
      ? entities.users.map((x) => ({
          id: x.email || String(x.id || ""),
          label: x.email || String(x.id || ""),
        }))
      : entities.groups.map((x) => ({ id: x.name || "", label: x.name || "" }));
  const ready = scope === "global" || !!target;
  useEffect(() => {
    setNotice("");
    setError("");
    setData(null);
    if (!ready) {
      setLoading(false);
      return;
    }
    setLoading(true);
    const controller = new AbortController();
    api<PolicyResponse>(query, "GET", undefined, controller.signal)
      .then((next) => {
        setData(next);
        setPolicy({ ...emptyPolicy, ...next.resolved });
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [query, ready, refresh]);
  function update<K extends keyof Policy>(key: K, value: Policy[K]) {
    setPolicy((p) => ({ ...p, [key]: value }));
    setNotice("");
  }
  const toggle = (
    key: "services" | "direct_services" | "categories",
    id: string,
  ) =>
    update(
      key,
      policy[key].includes(id)
        ? policy[key].filter((x) => x !== id)
        : [...policy[key], id],
    );
  async function save(confirmed = false) {
    if (policy.preset === "all-vpn" && !confirmed) {
      setConfirm(1);
      setPhrase("");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const cleaned = {
        ...policy,
        ...Object.fromEntries(
          (["domains", "ips", "direct_domains", "direct_ips"] as const).map(
            (key) => [key, policy[key].map((v) => v.trim()).filter(Boolean)],
          ),
        ),
      };
      const next = await api<PolicyResponse>(query, "PUT", {
        ...cleaned,
        ...(confirmed ? { confirm_all: true, confirm_phrase: phrase } : {}),
      });
      setData(next);
      setPolicy({ ...emptyPolicy, ...next.resolved });
      setNotice(
        "Профиль сохранён. Новые правила доступны после обновления подписки в клиенте.",
      );
      setConfirm(0);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  async function inherit() {
    setSaving(true);
    setError("");
    try {
      const next = await api<PolicyResponse>(query, "DELETE");
      setData(next);
      setPolicy({ ...emptyPolicy, ...next.resolved });
      setNotice("Включено наследование профиля.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  const selected = tab === "vpn" ? "services" : "direct_services";
  const filtered = catalog.services.filter((x) =>
    `${x.name} ${x.category} ${x.domains.join(" ")}`
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  return (
    <div className="routing-page">
      <section className="panel scope-panel">
        <div>
          <div className="section-kicker">Область применения</div>
          <h2>Чьи правила меняем?</h2>
        </div>
        <div className="scope-controls">
          <Select
            value={scope}
            onValueChange={(v) => {
              setScope(v);
              setTarget("");
            }}
          >
            <SelectTrigger aria-label="Область профиля">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(scopeNames).map(([id, name]) => (
                <SelectItem key={id} value={id}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {scope !== "global" && (
            <Select value={target} onValueChange={setTarget}>
              <SelectTrigger
                aria-label={scope === "user" ? "Пользователь" : "Группа"}
              >
                <SelectValue
                  placeholder={
                    scope === "user"
                      ? "Выберите пользователя"
                      : "Выберите группу"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                {targets
                  .filter((x) => x.id)
                  .map((x) => (
                    <SelectItem key={x.id} value={x.id}>
                      {x.label}
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          )}
        </div>
      </section>
      {error && (
        <div className="error-box" role="alert">
          <TriangleAlert size={16} />
          <span>{error}</span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setRefresh((v) => v + 1)}
          >
            Повторить
          </Button>
        </div>
      )}
      {notice && (
        <div className="success-box" role="status">
          <CircleCheck size={17} />
          {notice}
        </div>
      )}
      {!ready ? (
        <div className="panel empty-state">
          <Route />
          <h3>Выберите {scope === "user" ? "пользователя" : "группу"}</h3>
          <p>
            Профиль применяется к выбранной области и наследует общие правила.
          </p>
          {!targets.length && (
            <p>
              Сначала создайте {scope === "user" ? "пользователя" : "группу"} в
              соответствующем разделе.
            </p>
          )}
        </div>
      ) : loading ? (
        <div className="panel loading-line">
          <LoaderCircle className="animate-spin" /> Загружаем профиль…
        </div>
      ) : (
        data && (
          <>
            <div className="inheritance-row">
              <span>
                <ArrowDownRight size={15} />
                {data.policy
                  ? `Собственный профиль · ${scopeNames[scope].toLowerCase()}`
                  : `Наследует: ${sourceName(data.source)}`}
              </span>
              {scope !== "global" && data.policy && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={saving}
                  onClick={() => void inherit()}
                >
                  Вернуть наследование
                </Button>
              )}
              <span className="inheritance-order">
                Общий <ArrowRight size={12} /> Группа <ArrowRight size={12} />{" "}
                Пользователь
              </span>
            </div>
            <section aria-labelledby="preset-title">
              <div className="section-heading">
                <div>
                  <h2 id="preset-title">Режим маршрутизации</h2>
                  <p>Выберите, какой трафик пойдёт через VPN.</p>
                </div>
                <Badge variant="outline">5 профилей</Badge>
              </div>
              <div className="preset-grid">
                {catalog.presets.map((preset, i) => {
                  const Icon = presetIcons[i] || Route;
                  return (
                    <button
                      type="button"
                      key={preset.id}
                      className={`preset ${policy.preset === preset.id ? "selected" : ""} ${preset.dangerous || preset.id === "all-vpn" ? "danger" : ""}`}
                      onClick={() => update("preset", preset.id)}
                      aria-pressed={policy.preset === preset.id}
                    >
                      <div className="preset-top">
                        <Icon size={19} />
                        <span className="preset-check">
                          {policy.preset === preset.id && <Check size={11} />}
                        </span>
                      </div>
                      <h3>{preset.label}</h3>
                      <p>{preset.description}</p>
                      {preset.id === "blocked-both" && (
                        <span className="preset-note">По умолчанию</span>
                      )}
                      {preset.id === "all-vpn" && (
                        <span className="preset-note">
                          Двойное подтверждение
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </section>
            {policy.preset === "all-vpn" && (
              <div className="danger-box">
                <TriangleAlert size={19} />
                <div>
                  <strong>Весь внешний трафик будет направлен через VPN</strong>
                  <p>
                    Это увеличит расход трафика и может повлиять на доступ к
                    локальным сервисам. Явные исключения останутся прямыми.
                  </p>
                </div>
              </div>
            )}
            <section className="panel constructor">
              <div className="panel-heading">
                <div>
                  <div className="section-kicker">
                    {policy.preset === "custom"
                      ? "Конструктор"
                      : "Исключения и сервисы"}
                  </div>
                  <h2>Правила по сервисам</h2>
                  <p>Прямые исключения применяются раньше правил VPN.</p>
                </div>
                <Tabs value={tab} onValueChange={setTab}>
                  <TabsList>
                    <TabsTrigger value="vpn">
                      Через VPN{" "}
                      <span className="tab-count">
                        {policy.services.length}
                      </span>
                    </TabsTrigger>
                    <TabsTrigger value="direct">
                      Напрямую{" "}
                      <span className="tab-count">
                        {policy.direct_services.length}
                      </span>
                    </TabsTrigger>
                  </TabsList>
                </Tabs>
              </div>
              {tab === "vpn" && policy.preset !== "custom" ? (
                <div className="constructor-prompt">
                  <Route size={20} />
                  <div>
                    <strong>Сервисы VPN определяет выбранный профиль</strong>
                    <p>Для своего набора сервисов включите конструктор.</p>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => update("preset", "custom")}
                  >
                    Настроить вручную
                  </Button>
                </div>
              ) : (
                <>
                  {tab === "vpn" && catalog.categories.length > 0 && (
                    <div className="category-list">
                      {catalog.categories.map((category) => (
                        <label className="category-item" key={category.id}>
                          <Checkbox
                            checked={policy.categories.includes(category.id)}
                            onCheckedChange={() =>
                              toggle("categories", category.id)
                            }
                          />
                          <span>
                            <strong>{category.label}</strong>
                            <small>{category.description}</small>
                          </span>
                        </label>
                      ))}
                    </div>
                  )}
                  <div className="service-toolbar">
                    <div className="search-field">
                      <Search size={16} />
                      <Input
                        placeholder="Найти компанию или домен…"
                        aria-label="Поиск сервиса"
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                      />
                    </div>
                    <span>{filtered.length} сервисов</span>
                  </div>
                  <div className="service-grid">
                    {filtered.length ? (
                      filtered.map((service) => (
                        <label
                          key={service.id}
                          className={`service-item ${policy[selected].includes(service.id) ? "checked" : ""}`}
                        >
                          <Checkbox
                            checked={policy[selected].includes(service.id)}
                            onCheckedChange={() => toggle(selected, service.id)}
                          />
                          <span>
                            <strong>{service.name}</strong>
                            <small>
                              {service.category ||
                                service.domains[0] ||
                                service.id}
                            </small>
                          </span>
                          {service.android_packages.length > 0 && (
                            <Smartphone size={14} className="service-mobile" />
                          )}
                        </label>
                      ))
                    ) : (
                      <p className="empty-inline">
                        {search
                          ? "Ничего не найдено. Попробуйте другой запрос."
                          : "В каталоге пока нет сервисов."}
                      </p>
                    )}
                  </div>
                </>
              )}
              <details className="advanced">
                <summary>Свои домены и IP-адреса</summary>
                <div className="custom-fields">
                  {(
                    [
                      ["domains", "Домены через VPN"],
                      ["ips", "IP/CIDR через VPN"],
                      ["direct_domains", "Домены напрямую"],
                      ["direct_ips", "IP/CIDR напрямую"],
                    ] as const
                  ).map(([key, label]) => (
                    <div key={key}>
                      <Label htmlFor={key}>{label}</Label>
                      <Textarea
                        id={key}
                        placeholder={
                          key.includes("ips") ? "203.0.113.0/24" : "example.com"
                        }
                        className="mono"
                        value={policy[key].join("\n")}
                        onChange={(e) =>
                          update(key, e.target.value.split("\n"))
                        }
                      />
                      <small>По одному значению в строке</small>
                    </div>
                  ))}
                </div>
              </details>
            </section>
            <section className="panel client-panel">
              <div className="panel-heading">
                <div>
                  <h2>Клиенты и устройства</h2>
                  <p>Возможности зависят от приложения и формата подписки.</p>
                </div>
                <Select
                  value={policy.platform || "auto"}
                  onValueChange={(v) => update("platform", v)}
                >
                  <SelectTrigger
                    aria-label="Платформа"
                    className="platform-select"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="auto">Все устройства</SelectItem>
                    <SelectItem value="android">Android</SelectItem>
                    <SelectItem value="ios">iOS</SelectItem>
                    <SelectItem value="desktop">Компьютер</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="client-rules">
                <p>
                  <Smartphone size={16} />
                  <span>
                    <strong>Android</strong> · Исключения пакетов работают в
                    поддерживающих их клиентах.
                  </span>
                </p>
                <p>
                  <Globe2 size={16} />
                  <span>
                    <strong>iOS</strong> · Правила доменов и IP. Системное
                    исключение отдельных приложений недоступно.
                  </span>
                </p>
              </div>
              <details className="advanced">
                <summary>Совместимость приложений</summary>
                <div className="client-list">
                  {catalog.clients.map((client) => (
                    <div key={client.id}>
                      <strong>{client.name}</strong>
                      <span>{listValue(client.platforms)}</span>
                      <p>{listValue(client.capabilities)}</p>
                      {!!client.limitations && (
                        <small>{listValue(client.limitations)}</small>
                      )}
                    </div>
                  ))}
                </div>
              </details>
            </section>
            <div className="save-bar">
              <span>
                <span className="status-dot" />
                Область: <strong>{target || "все пользователи"}</strong>
              </span>
              <Button disabled={saving} onClick={() => void save()}>
                {saving ? <LoaderCircle className="animate-spin" /> : <Save />}
                Сохранить профиль
              </Button>
            </div>
          </>
        )
      )}
      <Dialog
        open={confirm > 0}
        onOpenChange={(open) => {
          if (!open && !saving) setConfirm(0);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="text-red-700">
              Весь трафик через VPN
            </DialogTitle>
            <DialogDescription>
              {confirm === 1 ? "Подтверждение 1 из 2" : "Подтверждение 2 из 2"}
            </DialogDescription>
          </DialogHeader>
          {confirm === 1 ? (
            <>
              <div className="danger-box">
                <TriangleAlert />
                <p>
                  Профиль перенаправит весь внешний трафик выбранной области
                  через VPN. Это может увеличить расход трафика и изменить
                  доступность сервисов.
                </p>
              </div>
              <div className="dialog-actions">
                <Button variant="outline" onClick={() => setConfirm(0)}>
                  Отмена
                </Button>
                <Button variant="destructive" onClick={() => setConfirm(2)}>
                  Понимаю, продолжить
                </Button>
              </div>
            </>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void save(true);
              }}
            >
              <Label htmlFor="confirm-phrase">
                Для подтверждения введите <strong>ВЕСЬ ТРАФИК</strong>
              </Label>
              <Input
                id="confirm-phrase"
                className="mt-3"
                value={phrase}
                onChange={(e) => setPhrase(e.target.value)}
                autoComplete="off"
                autoFocus
              />
              <div className="dialog-actions">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setConfirm(0)}
                >
                  Отмена
                </Button>
                <Button
                  type="submit"
                  variant="destructive"
                  disabled={phrase !== "ВЕСЬ ТРАФИК" || saving}
                >
                  {saving && <LoaderCircle className="animate-spin" />}Применить
                  ко всему трафику
                </Button>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
