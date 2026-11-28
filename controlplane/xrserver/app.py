import contextlib
import hmac
import ipaddress
import logging
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from .adapters import adapt_subscription
from .auth import AuthSessions, verify_password
from .catalog import RU_ONLY_SOURCE, ListCache, catalog
from .config import Config
from .policies import PolicyStore, with_legacy_rules
from .sessions import SessionManager
from .upstream import HelperSnapshot, fetch_subscription

LOG = logging.getLogger("xrserver")
COOKIE = "xr_control_session"
HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "content-encoding",
    "set-cookie",
    "server",
    "date",
}


def create_app(config=None):
    config = Config.from_value(config)
    auth = AuthSessions(config.session_ttl)
    policies = PolicyStore(config.database_path)
    policies.migrate_legacy(config.state_dir)
    sessions = SessionManager(config)
    lists = ListCache(config.state_dir, extra_sources=[RU_ONLY_SOURCE])
    stop_refresh = threading.Event()

    def refresh_loop():
        while not stop_refresh.is_set():
            lists.refresh()
            stop_refresh.wait(86400)

    @asynccontextmanager
    async def lifespan(application):
        if config.catalog_refresh:
            threading.Thread(target=refresh_loop, daemon=True).start()
        yield
        stop_refresh.set()
        sessions.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.config = config
    app.state.policies = policies
    app.state.sessions = sessions
    app.state.snapshot_provider = HelperSnapshot(config)
    app.state.lists = lists

    @app.middleware("http")
    async def security(request, call_next):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            try:
                if int(request.headers.get("content-length", "0")) > 2 << 20:
                    return JSONResponse(
                        {"detail": "Запрос слишком большой"}, status_code=413
                    )
            except ValueError:
                return JSONResponse(
                    {"detail": "Некорректная длина запроса"}, status_code=400
                )
        response = await call_next(request)
        response.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
            }
        )
        if request.url.path.startswith(config.base_path):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
            )
        return response

    def origin(request):
        if request.headers.get("origin", "").rstrip("/") != config.public_origin:
            raise HTTPException(403, "Недопустимый Origin")

    def principal(request: Request):
        authorization = request.headers.get("authorization", "")
        if authorization.startswith("Bearer "):
            addresses = [request.client.host if request.client else ""]
            # Reverse proxies must overwrite X-Forwarded-For; never accept a remote
            # Bearer caller merely because the TCP connection came from a proxy.
            forwarded = request.headers.get("x-forwarded-for", "")
            if forwarded:
                addresses.extend(v.strip() for v in forwarded.split(","))
            try:
                if not all(
                    ipaddress.ip_address(address).is_loopback for address in addresses
                ):
                    raise ValueError()
            except ValueError:
                raise HTTPException(
                    403, "Машинный токен доступен только через loopback"
                )
            if not config.machine_token or not hmac.compare_digest(
                authorization[7:], config.machine_token
            ):
                raise HTTPException(401, "Неверный машинный токен")
            return "machine"
        sid = request.cookies.get(COOKIE, "")
        session = auth.get(sid)
        if not session:
            raise HTTPException(401, "Требуется вход")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin(request)
            if not hmac.compare_digest(
                request.headers.get("x-csrf-token", ""), session["csrf"]
            ):
                raise HTTPException(403, "Неверный CSRF-токен")
        return "browser:" + sid

    def snapshot():
        try:
            return app.state.snapshot_provider()
        except RuntimeError as error:
            raise HTTPException(502, str(error)) from error

    def policy_state(scope, target, entities=None):
        entities = entities or snapshot()
        group = ""
        if scope == "user":
            user = next(
                (u for u in entities["users"] if u.get("email") == target), None
            )
            if not user:
                raise HTTPException(404, "Пользователь не найден")
            group = user.get("group") or ""
        if scope == "group":
            names = [
                g if isinstance(g, str) else g.get("name", "")
                for g in entities["groups"]
            ]
            if target not in names:
                raise HTTPException(404, "Группа не найдена")
        try:
            return policies.get(scope, target, group)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    router = APIRouter(prefix=config.base_path.rstrip("/") + "/api")

    @router.post("/auth/login")
    def login(request: Request, body: dict, response: Response):
        origin(request)
        address = request.client.host if request.client else "unknown"
        if not auth.allowed(address):
            raise HTTPException(429, "Слишком много попыток. Повторите через 5 минут")
        if not verify_password(body.get("password"), config.password_hash):
            auth.failed(address)
            raise HTTPException(401, "Неверный пароль")
        old = request.cookies.get(COOKIE, "")
        auth.delete(old)
        sid, csrf = auth.create()
        response.set_cookie(
            COOKIE,
            sid,
            httponly=True,
            secure=config.secure_cookies,
            samesite="strict",
            path=config.base_path,
            max_age=config.session_ttl,
        )
        return {"csrf": csrf}

    @router.get("/auth/session")
    def auth_session(request: Request, owner=Depends(principal)):
        if owner == "machine":
            return {"csrf": "", "machine": True}
        return {"csrf": auth.get(request.cookies.get(COOKIE, ""))["csrf"]}

    @router.post("/auth/logout")
    def logout(request: Request, response: Response, owner=Depends(principal)):
        sid = request.cookies.get(COOKIE, "")
        # Terminate browser-owned pending operations when signing out.
        if sessions.active_id:
            with contextlib.suppress(PermissionError, KeyError):
                sessions.cancel(sessions.active_id, owner)
        auth.delete(sid)
        response.delete_cookie(COOKIE, path=config.base_path)
        return {"ok": True}

    @router.get("/catalog")
    def get_catalog(owner=Depends(principal)):
        return catalog()

    @router.post("/catalog/refresh")
    def refresh_catalog(owner=Depends(principal)):
        return {"status": lists.refresh()}

    @router.get("/entities")
    def entities(owner=Depends(principal)):
        current = snapshot()
        groups = [
            {
                "name": g if isinstance(g, str) else g.get("name", ""),
                "members": sum(
                    1
                    for user in current["users"]
                    if user.get("group")
                    == (g if isinstance(g, str) else g.get("name", ""))
                ),
            }
            for g in current["groups"]
        ]
        return {
            "users": current["users"],
            "groups": groups,
            "inbounds": current["inbounds"],
        }

    @router.get("/overview")
    def overview(owner=Depends(principal)):
        current = snapshot()
        status = {
            key: {
                "updated": value.get("updated"),
                "domains": len(value.get("domains", [])),
                "ips": len(value.get("ips", [])),
                "error": value.get("error"),
            }
            for key, value in lists.load().items()
        }
        return {
            "users": len(current["users"]),
            "groups": len(current["groups"]),
            "inbounds": len(current["inbounds"]),
            "stats": current.get("stats", {}),
            "policy": policies.resolve()["resolved"],
            "catalog_status": status,
            "active_session": sessions.active_id,
        }

    @router.get("/downloads/panel.pdf")
    def download_pdf(owner=Depends(principal)):
        path = Path(config.state_dir) / "panel.pdf"
        if not path.is_file():
            raise HTTPException(404, "PDF ещё не создан. Выполните раздел PDF")
        return FileResponse(path, media_type="application/pdf", filename="panel.pdf")

    @router.get("/policies")
    def get_policy(scope: str = "global", target: str = "", owner=Depends(principal)):
        return policy_state(scope, target)

    @router.put("/policies")
    def put_policy(
        body: dict, scope: str = "global", target: str = "", owner=Depends(principal)
    ):
        policy_state(scope, target)
        try:
            policies.put(scope, target, body)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return policy_state(scope, target)

    @router.delete("/policies")
    def delete_policy(
        scope: str = "global", target: str = "", owner=Depends(principal)
    ):
        policy_state(scope, target)
        policies.delete(scope, target)
        return policy_state(scope, target)

    def session_call(function, *args):
        try:
            return function(*args)
        except KeyError as error:
            raise HTTPException(404, str(error)) from error
        except PermissionError as error:
            raise HTTPException(403, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error
        except OSError as error:
            LOG.exception("Unable to spawn manager")
            raise HTTPException(503, "Не удалось запустить менеджер") from error

    @router.post("/sessions")
    def start_session(body: dict, owner=Depends(principal)):
        return session_call(sessions.start, body.get("section", "manager"), owner)

    @router.get("/sessions/{sid}")
    def get_session(sid: str, owner=Depends(principal)):
        return session_call(sessions.get, sid, owner)

    @router.post("/sessions/{sid}/answer")
    def answer_session(sid: str, body: dict, owner=Depends(principal)):
        return session_call(sessions.answer, sid, owner, body)

    @router.delete("/sessions/{sid}")
    def cancel_session(sid: str, owner=Depends(principal)):
        return session_call(sessions.cancel, sid, owner)

    app.include_router(router)

    @app.get(config.base_path.rstrip("/"), include_in_schema=False)
    def slash_redirect():
        from fastapi.responses import RedirectResponse

        return RedirectResponse(config.base_path, status_code=307)

    @app.get(config.base_path + "{asset:path}", include_in_schema=False)
    def frontend(asset: str):
        if not config.webui_enabled:
            raise HTTPException(404, "WebUI отключён")
        if asset.startswith("api/"):
            raise HTTPException(404, "Не найдено")
        root = Path(config.static_dir).resolve()
        path = (root / asset).resolve()
        if path != root and root not in path.parents:
            raise HTTPException(404, "Не найдено")
        if path.is_file():
            return FileResponse(path)
        index = root / "index.html"
        if not index.is_file():
            raise HTTPException(503, "WebUI ещё не собран")
        return FileResponse(index)

    def add_gateway(prefix, format):
        @app.get(
            prefix + "{identifier}",
            include_in_schema=False,
            name="subscription-" + format,
        )
        def gateway(identifier: str, request: Request):
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", identifier):
                raise HTTPException(404, "Подписка не найдена")
            current = snapshot()
            user = next(
                (u for u in current["users"] if u.get("subId") == identifier), None
            )
            if not user:
                raise HTTPException(404, "Подписка не найдена")
            policy = policies.resolve(user.get("email", ""), user.get("group") or "")[
                "resolved"
            ]
            try:
                policy = with_legacy_rules(policy, config.state_dir)
                status, body, headers = fetch_subscription(
                    config,
                    prefix + identifier,
                    request.url.query,
                    request.headers.get("user-agent", ""),
                    request.headers.get("accept", ""),
                )
                headers = {
                    key.lower(): value
                    for key, value in headers.items()
                    if key.lower() not in HOP_HEADERS
                }
                if status == 200:
                    body, headers = adapt_subscription(
                        body,
                        headers,
                        format,
                        policy,
                        request.headers.get("user-agent", ""),
                        lists.load(),
                        platform_hint=request.headers.get("x-device-os", ""),
                    )
            except (OSError, ValueError, TypeError, KeyError) as error:
                LOG.warning("Subscription adaptation failed: %s", type(error).__name__)
                raise HTTPException(
                    502, "Не удалось обработать подписку панели"
                ) from error
            headers["cache-control"] = "private, no-store"
            return Response(content=body, status_code=status, headers=headers)

    for prefix, format in (
        (config.sub_path, "links"),
        (config.json_path, "xray"),
        (config.clash_path, "mihomo"),
    ):
        add_gateway(prefix, format)
    return app
