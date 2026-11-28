import { useEffect, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  Check,
  ChevronRight,
  CircleHelp,
  Copy,
  Download,
  Globe2,
  Group,
  LayoutDashboard,
  LoaderCircle,
  LockKeyhole,
  LogOut,
  Menu,
  Network,
  RefreshCw,
  Route,
  Search,
  Server,
  Settings2,
  Shield,
  ShieldCheck,
  Terminal,
  TriangleAlert,
  Users,
  Wrench,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Operation } from "@/components/Operation";
import { Routing } from "@/components/Routing";
import { api, ApiError, downloadPdf, setCsrf } from "@/lib/api";
import { userStatus, userTraffic } from "@/lib/entities";
import type { Catalog, Entities, Entity, Overview, Session } from "@/lib/types";

const navigation: {
  id: string;
  label: string;
  icon: LucideIcon;
  group?: boolean;
}[] = [
  { id: "overview", label: "Обзор", icon: LayoutDashboard },
  { id: "users", label: "Пользователи", icon: Users },
  { id: "groups", label: "Группы", icon: Group },
  { id: "inbounds", label: "Подключения", icon: Network },
  { id: "routing", label: "Маршрутизация", icon: Route, group: true },
  { id: "web", label: "Сайты и сервисы", icon: Globe2 },
  { id: "nodes", label: "Узлы", icon: Server },
  { id: "settings", label: "Система", icon: Settings2, group: true },
  { id: "diag", label: "Диагностика", icon: Activity },
];
const titles: Record<string, [string, string]> = {
  overview: [
    "Обзор сервера",
    "Состояние системы, пользователи и быстрые действия.",
  ],
  users: ["Пользователи", "Персональные подключения, лимиты и подписки."],
  groups: ["Группы", "Общие настройки и управление участниками."],
  inbounds: ["Подключения", "Inbound-ы, протоколы и доступные порты."],
  routing: [
    "Маршрутизация",
    "Правила трафика для всех, групп и отдельных пользователей.",
  ],
  web: ["Сайты и сервисы", "Домены, HTTPS и сервисы за обратным прокси."],
  nodes: ["Узлы", "Подключение и обслуживание удалённых серверов."],
  settings: ["Система", "Настройки, обслуживание и обновление сервера."],
  diag: ["Диагностика", "Проверка подключения, служб и сетевой доступности."],
};
const emptyEntities: Entities = { users: [], groups: [], inbounds: [] };
const entityName = (x: Entity) =>
  x.email || x.name || x.remark || String(x.id || "—");

export default function App() {
  const [auth, setAuth] = useState<"checking" | "login" | "ready">("checking");
  const [authError, setAuthError] = useState("");
  const [page, setPage] = useState("overview");
  const [mobile, setMobile] = useState(false);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [entities, setEntities] = useState<Entities>(emptyEntities);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [starting, setStarting] = useState(false);
  useEffect(() => {
    const unauthorized = () => {
      setAuth("login");
      setSession(null);
      setCsrf("");
    };
    window.addEventListener("xr-unauthorized", unauthorized);
    void api<{ csrf: string }>("auth/session")
      .then((data) => {
        setCsrf(data.csrf);
        setAuth("ready");
      })
      .catch((e) => {
        setAuth("login");
        if (!(e instanceof ApiError && e.status === 401))
          setAuthError(e.message);
      });
    return () => window.removeEventListener("xr-unauthorized", unauthorized);
  }, []);
  async function load() {
    setLoading(true);
    setError("");
    const results = await Promise.allSettled([
      api<Catalog>("catalog"),
      api<Entities>("entities"),
      api<Overview>("overview"),
    ]);
    if (results[0].status === "fulfilled") setCatalog(results[0].value);
    if (results[1].status === "fulfilled") setEntities(results[1].value);
    if (results[2].status === "fulfilled") setOverview(results[2].value);
    const failure = results.find((x) => x.status === "rejected");
    if (failure?.status === "rejected") setError(failure.reason.message);
    setUpdated(
      new Date().toLocaleTimeString("ru-RU", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    );
    setLoading(false);
  }
  useEffect(() => {
    if (auth === "ready") void load();
  }, [auth]);
  async function start(section: string) {
    if (session || starting) return;
    setStarting(true);
    setError("");
    try {
      setSession(await api<Session>("sessions", "POST", { section }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setStarting(false);
    }
  }
  async function resume(id: string) {
    try {
      setSession(await api<Session>(`sessions/${encodeURIComponent(id)}`));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  function navigate(id: string) {
    setPage(id);
    setMobile(false);
    if (!["overview", "routing"].includes(id)) void start(id);
  }
  async function logout() {
    try {
      await api("auth/logout", "POST");
      setAuth("login");
      setCsrf("");
      setSession(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (auth === "checking")
    return (
      <div className="boot">
        <Brand />
        <LoaderCircle className="animate-spin" />
        <p>Подключаемся к серверу…</p>
      </div>
    );
  if (auth === "login")
    return <Login initialError={authError} onLogin={() => setAuth("ready")} />;
  return (
    <div className="app-shell">
      {mobile && (
        <button
          className="sidebar-backdrop"
          aria-label="Закрыть навигацию"
          onClick={() => setMobile(false)}
        />
      )}
      <aside className={`sidebar ${mobile ? "is-open" : ""}`}>
        <div className="sidebar-brand">
          <Brand />
          <button
            className="mobile-close"
            aria-label="Закрыть меню"
            onClick={() => setMobile(false)}
          >
            <X size={20} />
          </button>
        </div>
        <div className="workspace-label">УПРАВЛЕНИЕ СЕРВЕРОМ</div>
        <nav aria-label="Основная навигация">
          {navigation.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${page === item.id ? "active" : ""} ${item.group ? "nav-group" : ""}`}
              onClick={() => navigate(item.id)}
              aria-current={page === item.id ? "page" : undefined}
            >
              <item.icon size={18} />
              <span>{item.label}</span>
              {page === item.id && <span className="nav-indicator" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="protected">
            <span className="protected-icon">
              <ShieldCheck size={19} />
            </span>
            <span>
              <strong>Панель управления</strong>
              <small>Защищённый доступ</small>
            </span>
          </div>
          <button onClick={() => void logout()} className="logout">
            <LogOut size={16} />
            Выйти из аккаунта
          </button>
          <div className="sidebar-caption">
            3x-ui_reverse <span>CONTROL PLANE</span>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            <Button
              className="mobile-menu"
              variant="ghost"
              size="icon"
              onClick={() => setMobile(true)}
              aria-label="Открыть навигацию"
            >
              <Menu />
            </Button>
            <span>Сервер</span>
            <ChevronRight size={12} />
            <strong>{navigation.find((x) => x.id === page)?.label}</strong>
          </div>
          <div className="topbar-right">
            <span className="session-status">
              <span className="status-dot" />
              API подключён
            </span>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void start("manager")}
              disabled={starting || !!session}
            >
              <Terminal />
              Менеджер
            </Button>
          </div>
        </header>
        <main>
          <div className="page-heading">
            <div>
              <div className="eyebrow">
                3X-UI REVERSE <span>/</span> КОНСОЛЬ
              </div>
              <h1>{titles[page][0]}</h1>
              <p>{titles[page][1]}</p>
            </div>
            <Button
              variant="outline"
              className="refresh-button"
              disabled={loading}
              onClick={() => void load()}
            >
              <RefreshCw className={loading ? "animate-spin" : ""} />
              <span>Обновить</span>
            </Button>
          </div>
          {error && (
            <div className="error-box" role="alert">
              <TriangleAlert size={17} />
              <span>{error}</span>
              <Button variant="outline" size="sm" onClick={() => void load()}>
                Повторить
              </Button>
            </div>
          )}
          {starting && (
            <div className="loading-banner" role="status">
              <LoaderCircle className="animate-spin" size={17} /> Открываем
              менеджер сервера…
            </div>
          )}
          {page === "overview" && (
            <OverviewPage
              data={overview}
              catalog={catalog}
              loading={loading}
              updated={updated}
              start={start}
              navigate={navigate}
              resume={resume}
            />
          )}
          {["users", "groups", "inbounds"].includes(page) && (
            <EntitiesPage
              kind={page}
              entities={entities}
              loading={loading}
              start={start}
            />
          )}
          {page === "routing" &&
            (catalog ? (
              <>
                <Routing catalog={catalog} entities={entities} />
                <div className="legacy-link">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => void start("routing")}
                  >
                    <Terminal />
                    Открыть все операции маршрутизации
                    <ArrowRight />
                  </Button>
                </div>
              </>
            ) : (
              <div className="panel empty-state">
                {loading ? (
                  <LoaderCircle className="animate-spin" />
                ) : (
                  <TriangleAlert />
                )}
                <h3>{loading ? "Загружаем каталог…" : "Каталог недоступен"}</h3>
                <p>Проверьте соединение с сервером и повторите загрузку.</p>
                <Button variant="outline" onClick={() => void load()}>
                  Повторить
                </Button>
              </div>
            ))}
          {["web", "nodes", "settings", "diag"].includes(page) && (
            <ToolsPage page={page} start={start} />
          )}
          <footer className="page-footer">
            <span>
              <LockKeyhole size={12} /> Доступ по защищённой сессии
            </span>
            <span>3x-ui_reverse</span>
          </footer>
        </main>
      </div>
      {session && (
        <Operation
          session={session}
          onChange={setSession}
          onClose={() => {
            setSession(null);
            void load();
          }}
        />
      )}
    </div>
  );
}

function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark">
        <Network size={21} strokeWidth={1.8} />
      </span>
      <span>
        3x-ui<span className="brand-reverse">reverse</span>
      </span>
    </div>
  );
}
function Login({
  onLogin,
  initialError,
}: {
  onLogin: () => void;
  initialError: string;
}) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState(initialError);
  const [busy, setBusy] = useState(false);
  const [visible, setVisible] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const data = await api<{ csrf: string }>("auth/login", "POST", {
        password,
      });
      setCsrf(data.csrf);
      onLogin();
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 401
          ? "Неверный пароль. Попробуйте ещё раз."
          : (e as Error).message,
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-page">
      <header>
        <Brand />
        <span className="login-version">ПАНЕЛЬ УПРАВЛЕНИЯ СЕРВЕРОМ</span>
      </header>
      <main className="login-main">
        <div className="login-intro">
          <span className="login-lock">
            <ShieldCheck size={27} />
          </span>
          <div className="eyebrow">АДМИНИСТРАТОР</div>
          <h1>Вход в консоль</h1>
          <p>Сервер, подключения и правила маршрутизации — в одном месте.</p>
        </div>
        <form className="login-form" onSubmit={(e) => void submit(e)}>
          {error && (
            <div className="error-box" role="alert">
              <TriangleAlert size={16} />
              {error}
            </div>
          )}
          <Label htmlFor="password">Пароль администратора</Label>
          <div className="password-field">
            <Input
              id="password"
              name="password"
              type={visible ? "text" : "password"}
              autoComplete="current-password"
              placeholder="Введите пароль"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoFocus
            />
            <button
              type="button"
              aria-label={visible ? "Скрыть пароль" : "Показать пароль"}
              onClick={() => setVisible(!visible)}
            >
              {visible ? "Скрыть" : "Показать"}
            </button>
          </div>
          <Button
            disabled={busy || !password}
            type="submit"
            className="login-submit"
          >
            {busy ? (
              <LoaderCircle className="animate-spin" />
            ) : (
              <>
                Войти в панель
                <ArrowRight size={16} />
              </>
            )}
          </Button>
          <div className="login-help">
            <LockKeyhole size={14} />
            <span>Используйте пароль, заданный при установке панели.</span>
          </div>
        </form>
        <div className="login-footer">
          3x-ui_reverse <span>·</span> Защищённое управление
        </div>
      </main>
      <div className="login-bottom">Ваш сервер. Ваши правила.</div>
    </div>
  );
}

function OverviewPage({
  data,
  catalog,
  loading,
  updated,
  start,
  navigate,
  resume,
}: {
  data: Overview | null;
  catalog: Catalog | null;
  loading: boolean;
  updated: string;
  start: (section: string) => Promise<void>;
  navigate: (page: string) => void;
  resume: (id: string) => Promise<void>;
}) {
  const preset = catalog?.presets.find((x) => x.id === data?.policy?.preset);
  return (
    <div className="overview-page">
      <div className="overview-status">
        <span>
          <span className="status-dot" />
          {data ? "Данные сервера доступны" : "Ожидаем данные сервера"}
        </span>
        <small>{updated && `Обновлено в ${updated}`}</small>
      </div>
      <div className="metrics">
        {(
          [
            {
              key: "users",
              label: "Пользователи",
              icon: Users,
              note: "Персональные подписки",
            },
            {
              key: "groups",
              label: "Группы",
              icon: Group,
              note: "Общие настройки доступа",
            },
            {
              key: "inbounds",
              label: "Подключения",
              icon: Network,
              note: "Inbound-ы на сервере",
            },
          ] as const
        ).map((item) => (
          <button
            key={item.key}
            className="metric"
            onClick={() => navigate(item.key)}
          >
            <div className="metric-top">
              <span>{item.label}</span>
              <item.icon size={18} />
            </div>
            {loading && !data ? (
              <Skeleton className="h-10 w-16 my-3" />
            ) : (
              <strong>{data ? data[item.key] : "—"}</strong>
            )}
            <div className="metric-bottom">
              <small>{item.note}</small>
              <ArrowDownRight size={17} />
            </div>
          </button>
        ))}
      </div>
      <div className="overview-columns">
        <section className="panel routing-summary">
          <div className="panel-heading">
            <div>
              <div className="section-kicker">Общий профиль</div>
              <h2>Маршрутизация трафика</h2>
            </div>
            <span className="icon-tile">
              <Route size={21} />
            </span>
          </div>
          <div className="current-preset">
            <Badge
              className={
                data?.policy?.preset === "all-vpn"
                  ? "bg-red-100 text-red-700"
                  : "bg-emerald-50 text-emerald-800"
              }
            >
              <span className="status-dot" />
              {data ? "Применяется" : "Нет данных"}
            </Badge>
            <h3>
              {preset?.label || data?.policy?.preset || "Профиль недоступен"}
            </h3>
            <p>
              {preset?.description ||
                "После загрузки здесь появятся текущие общие правила маршрутизации."}
            </p>
          </div>
          <div className="routing-flow">
            <span>Устройство</span>
            <ArrowRight size={14} />
            <span className="flow-active">
              <Shield size={13} />
              Правила
            </span>
            <ArrowRight size={14} />
            <span>VPN / напрямую</span>
          </div>
          <div className="panel-bottom">
            <span>
              {data?.policy?.direct_services?.length || 0} прямых исключений
            </span>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => navigate("routing")}
            >
              Настроить
              <ArrowRight />
            </Button>
          </div>
        </section>
        <section className="panel quick-actions">
          <div className="panel-heading">
            <div>
              <div className="section-kicker">Быстрый доступ</div>
              <h2>Управление сервером</h2>
            </div>
            <Wrench size={18} />
          </div>
          {[
            {
              section: "users",
              icon: Users,
              title: "Управлять пользователями",
              text: "Добавление, лимиты и подписки",
            },
            {
              section: "status",
              icon: Activity,
              title: "Состояние служб",
              text: "Панель, прокси и подписки",
            },
            {
              section: "diag",
              icon: Wrench,
              title: "Запустить диагностику",
              text: "Сеть и доступность сервера",
            },
            {
              section: "version",
              icon: Download,
              title: "Проверить обновления",
              text: "Версии компонентов и менеджера",
            },
          ].map((a) => (
            <button
              className="quick-action"
              key={a.section}
              onClick={() => void start(a.section)}
            >
              <span className="action-icon">
                <a.icon size={18} />
              </span>
              <span>
                <strong>{a.title}</strong>
                <small>{a.text}</small>
              </span>
              <ChevronRight size={15} />
            </button>
          ))}
        </section>
      </div>
      <section className="info-strip">
        <span className="info-strip-icon">
          <Group size={21} />
        </span>
        <div>
          <h3>Правила с наследованием</h3>
          <p>
            Общий профиль задаёт основу. Группа и пользователь могут
            переопределить его для своих подключений.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => navigate("routing")}>
          Открыть профили
          <ArrowRight />
        </Button>
      </section>
      {data?.active_session && (
        <div className="loading-banner">
          <Terminal size={17} />
          <span>На сервере уже выполняется операция.</span>
          <Button
            size="sm"
            variant="outline"
            onClick={() => void resume(data.active_session!)}
          >
            Проверить состояние
          </Button>
        </div>
      )}
    </div>
  );
}

function EntitiesPage({
  kind,
  entities,
  loading,
  start,
}: {
  kind: string;
  entities: Entities;
  loading: boolean;
  start: (section: string) => Promise<void>;
}) {
  const [search, setSearch] = useState("");
  const [copied, setCopied] = useState("");
  const rows = entities[
    kind as keyof Pick<Entities, "users" | "groups" | "inbounds">
  ].filter((x) =>
    `${entityName(x)} ${x.group || ""} ${x.port || ""}`
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  return (
    <section className="panel entity-panel">
      <div className="entity-toolbar">
        <div className="search-field">
          <Search size={16} />
          <Input
            aria-label="Поиск"
            placeholder={
              kind === "users"
                ? "Поиск пользователя…"
                : kind === "groups"
                  ? "Поиск группы…"
                  : "Поиск подключения…"
            }
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <Button onClick={() => void start(kind)}>
          <Settings2 />
          Управление
        </Button>
      </div>
      {loading ? (
        <div className="table-skeleton">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : rows.length ? (
        <Table>
          <TableHeader>
            <TableRow>
              {(kind === "users"
                ? [
                    "Пользователь",
                    "Группа",
                    "Подключения",
                    "Трафик",
                    "Состояние",
                    "",
                  ]
                : kind === "groups"
                  ? ["Название группы", "Участники", ""]
                  : ["Подключение", "Протокол", "Порт", "Состояние", ""]
              ).map((name, i) => (
                <TableHead key={i}>{name}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row, i) => (
              <TableRow key={String(row.id || row.email || row.name || i)}>
                <TableCell>
                  <div className="entity-name">
                    <span className="entity-avatar">
                      {entityName(row).slice(0, 1).toUpperCase()}
                    </span>
                    <strong>{entityName(row)}</strong>
                  </div>
                </TableCell>
                {kind === "users" ? (
                  <>
                    <TableCell>
                      {row.group || <span className="muted">Без группы</span>}
                    </TableCell>
                    <TableCell className="mono">
                      {row.inboundIds?.length ?? "—"}
                    </TableCell>
                    <TableCell className="mono whitespace-nowrap">
                      {userTraffic(row)}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant="outline"
                        className={
                          userStatus(row).tone === "danger"
                            ? "text-red-700"
                            : userStatus(row).tone === "muted"
                              ? "text-slate-500"
                              : "text-emerald-700"
                        }
                      >
                        <span
                          className={`status-dot ${userStatus(row).tone === "active" ? "" : "off"}`}
                        />
                        {userStatus(row).label}
                      </Badge>
                    </TableCell>
                  </>
                ) : kind === "groups" ? (
                  <TableCell className="mono">
                    {row.members ?? row.clientCount ?? "—"}
                  </TableCell>
                ) : (
                  <>
                    <TableCell>
                      <Badge variant="secondary" className="mono uppercase">
                        {row.protocol || "—"}
                      </Badge>
                    </TableCell>
                    <TableCell className="mono">{row.port ?? "—"}</TableCell>
                    <TableCell>
                      <Badge
                        variant="outline"
                        className={
                          row.enable === false
                            ? "text-slate-500"
                            : "text-emerald-700"
                        }
                      >
                        {row.enable === false ? "Отключён" : "Включён"}
                      </Badge>
                    </TableCell>
                  </>
                )}
                <TableCell className="text-right">
                  {kind === "users" && row.subId ? (
                    <Button
                      variant="ghost"
                      size="icon"
                      title="Копировать ID подписки"
                      aria-label={`Копировать ID подписки ${entityName(row)}`}
                      onClick={() =>
                        void navigator.clipboard
                          .writeText(row.subId!)
                          .then(() => setCopied(row.subId!))
                      }
                    >
                      {copied === row.subId ? <Check /> : <Copy />}
                    </Button>
                  ) : null}
                  <Button
                    variant="ghost"
                    size="icon"
                    title="Открыть управление"
                    aria-label={`Управление ${entityName(row)}`}
                    onClick={() => void start(kind)}
                  >
                    <ChevronRight />
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : (
        <div className="empty-state">
          <Users />
          <h3>
            {search
              ? "Ничего не найдено"
              : kind === "users"
                ? "Пользователей пока нет"
                : kind === "groups"
                  ? "Групп пока нет"
                  : "Подключений пока нет"}
          </h3>
          <p>
            {search
              ? "Измените запрос и попробуйте снова."
              : "Откройте управление, чтобы добавить первую запись."}
          </p>
          {!search && (
            <Button variant="outline" onClick={() => void start(kind)}>
              Открыть управление
              <ArrowRight />
            </Button>
          )}
        </div>
      )}
      <div className="table-footer">Всего: {rows.length}</div>
    </section>
  );
}

function ToolsPage({
  page,
  start,
}: {
  page: string;
  start: (section: string) => Promise<void>;
}) {
  const [downloadError, setDownloadError] = useState("");
  const [downloading, setDownloading] = useState(false);
  async function download() {
    setDownloading(true);
    setDownloadError("");
    try {
      await downloadPdf();
    } catch (e) {
      setDownloadError((e as Error).message);
    } finally {
      setDownloading(false);
    }
  }
  const tools: Record<
    string,
    { section: string; icon: LucideIcon; title: string; text: string }[]
  > = {
    web: [
      {
        section: "web",
        icon: Globe2,
        title: "Сайты и сервисы",
        text: "Домены, корневая страница, Docker и сервисы по адресу host:port.",
      },
    ],
    nodes: [
      {
        section: "nodes",
        icon: Server,
        title: "Управление узлами",
        text: "Автоматическое и ручное подключение, проверка доступности и токены.",
      },
    ],
    settings: [
      {
        section: "control",
        icon: ShieldCheck,
        title: "WebUI и Telegram",
        text: "Пароль веб-панели, настройка бота и управление доступом.",
      },
      {
        section: "settings",
        icon: Settings2,
        title: "Параметры сервера",
        text: "Панель, подписки, домен, доступ и параметры управления.",
      },
      {
        section: "service",
        icon: Wrench,
        title: "Обслуживание",
        text: "Управление службами, восстановление и переустановка компонентов.",
      },
      {
        section: "version",
        icon: Download,
        title: "Обновления",
        text: "Проверка версий и установка обновлений менеджера.",
      },
      {
        section: "docker",
        icon: Server,
        title: "Docker",
        text: "Установка и обслуживание контейнерной среды.",
      },
      {
        section: "bbr",
        icon: Activity,
        title: "Ускорение сети",
        text: "Настройка TCP BBR и очередей CAKE.",
      },
      {
        section: "pdf",
        icon: Download,
        title: "Параметры подключения",
        text: "Создание PDF с параметрами установленного сервера.",
      },
      {
        section: "info",
        icon: CircleHelp,
        title: "Информация о сервере",
        text: "Конфигурация и сведения об установленной системе.",
      },
      {
        section: "remove",
        icon: TriangleAlert,
        title: "Удаление компонентов",
        text: "Выбор компонентов и подтверждение удаления в менеджере.",
      },
    ],
    diag: [
      {
        section: "diag",
        icon: Activity,
        title: "Диагностика сервера",
        text: "Проверки сети, конфигурации и скорости соединения.",
      },
      {
        section: "status",
        icon: ShieldCheck,
        title: "Состояние служб",
        text: "Проверка работы панели, обратного прокси и подписок.",
      },
      {
        section: "info",
        icon: CircleHelp,
        title: "Сведения о системе",
        text: "Просмотр параметров и текущей конфигурации.",
      },
    ],
  };
  return (
    <>
      {downloadError && (
        <div className="error-box" role="alert">
          <TriangleAlert size={16} />
          {downloadError}
        </div>
      )}
      <div className="tools-grid">
        {tools[page].map((tool) => (
          <section
            className={`panel tool-panel ${tool.section === "remove" ? "tool-danger" : ""}`}
            key={tool.section}
          >
            <span className="icon-tile">
              <tool.icon size={23} />
            </span>
            <h2>{tool.title}</h2>
            <p>{tool.text}</p>
            <Button variant="outline" onClick={() => void start(tool.section)}>
              {tool.section === "pdf" ? "Создать PDF" : "Открыть"}
              <ArrowRight />
            </Button>
            {tool.section === "pdf" && (
              <Button
                variant="ghost"
                className="mt-2"
                disabled={downloading}
                onClick={() => void download()}
              >
                {downloading ? (
                  <LoaderCircle className="animate-spin" />
                ) : (
                  <Download />
                )}
                Скачать PDF
              </Button>
            )}
          </section>
        ))}
      </div>
    </>
  );
}
