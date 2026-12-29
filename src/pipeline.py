import importlib, logging, re, threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from types import SimpleNamespace as NS
from typing import Any

from HM_requests import Request
from jinja2 import ChainableUndefined
from jinja2.sandbox import SandboxedEnvironment

log = logging.getLogger("hm.gateway")
_env = SandboxedEnvironment(undefined=ChainableUndefined)     # i template stanno nel DB: niente esecuzione di codice
_EXPR = re.compile(r"^\s*\{\{([^{}]*)\}\}\s*$")
_CAST = {"int": int, "float": float, "str": str, "bool": lambda v: str(v).lower() in ("1", "true", "yes", "si", "on")}
_DEFAULT_TEXT = "{% if svc %}{{svc.description}}: {% endif %}esito {{status}}"


class ApiError(Exception):
    """Da sollevare negli hook per fermare la richiesta con un codice HTTP e un messaggio."""
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


@dataclass
class Result:
    svc: Any                    # dispositivo (.id .code .description .area ...), None per le operazioni interne
    status: int                 # status HTTP del dispositivo; 500 = chiamata fallita
    data: Any                   # JSON restituito dal dispositivo
    error: Any = None
    ep: Any = None              # endpoint usato
    text: str = ""              # testo reso dal template
    fragment: Any = None        # parte di `data` per questo dispositivo


@dataclass
class Ctx:
    gw: Any                     # .db .registry .auth
    ws: Any                     # web service: .code .config .labels .endpoints
    user: Any                   # .id .chat_id .username .id_role .role_code  (None se pubblico)
    body: dict
    query: dict
    path: dict                  # parametri nel path, es. {serv}
    token: Any = None
    args: dict = field(default_factory=dict)        # estratti da config.args
    endpoints: list = field(default_factory=list)   # dispositivi selezionati (modificabile da `pre`)
    depth: int = 0
    check_roles: bool = True    # False negli step di una sequenza: vale il ruolo della sequenza

    @property
    def sender(self):           # sempre dall'utente autenticato, mai dal body
        return self.user.chat_id if self.user else None

    def vars(self, **extra):    # cio' che vedono i template
        me = {"sender": self.sender, "user": getattr(self.user, "username", None),
              "body": self.body, "query": self.query, "path": self.path}
        return {"ctx": me, "args": self.args, "labels": self.ws.labels, **extra}

    def invoke(self, code, query=None, body=None, check=True):
        """Esegue un altro web service per lo stesso utente. Ritorna il dict `out`.
        check=False salta il controllo di ruolo sul web service chiamato (lo usano le sequenze: vale il ruolo della sequenza)."""
        w = self.gw.registry.by_code(code)
        if not w:
            raise ApiError(404, f"web service sconosciuto: {code}")
        if check and w.auth_required and (not self.user or self.user.id_role not in w.roles):
            raise ApiError(403, f"operazione non consentita: {code}")
        if self.depth >= 3:
            raise ApiError(500, "troppe invocazioni annidate")
        return execute(Ctx(self.gw, w, self.user, body or {}, query or {}, {}, self.token,
                           depth=self.depth + 1, check_roles=check))

    def step(self, code, body=None, query=None, check=False):
        """Come invoke() ma pensato per gli script: non solleva mai e ritorna un Result pronto da restituire.
        ?group= e ?serv= della richiesta passano allo step (query li puo' sovrascrivere).
        r.status < 400 = step riuscito (tutti i dispositivi); r.data = {"ws", "text", "data", "results"}."""
        w = self.gw.registry.by_code(code)
        svc = NS(code=code, description=w.description if w else code)
        q = {**{k: self.query[k] for k in ("group", "serv") if k in self.query}, **(query or {})}
        try:
            out = self.invoke(code, q, body, check)
            status = 200 if out["status"] == "ok" else 502
        except ApiError as e:
            out, status = {"text": e.msg, "data": {}, "results": []}, e.code
        return Result(svc, status, {"ws": code, "text": out["text"], "data": out["data"], "results": out["results"]})


def render(obj, v):
    """Jinja su str/dict/list. Una stringa che e' SOLO '{{ expr }}' mantiene il tipo (int, lista, dict...)."""
    if isinstance(obj, str):
        m = _EXPR.match(obj)
        if m:
            return _env.compile_expression(m.group(1).strip(), undefined_to_none=True)(**v)
        return _env.from_string(obj).render(**v) if "{" in obj else obj
    if isinstance(obj, dict):
        return {k: render(x, v) for k, x in obj.items()}
    if isinstance(obj, list):
        return [render(x, v) for x in obj]
    return obj


def load(ref):
    """'modulo:funzione' -> callable. Solo `hooks.*` (tuo codice) e `gateway.internal` (handler di serie)."""
    mod, _, fn = ref.partition(":")
    if not (mod.startswith("hooks.") or mod == "src.internal") or not fn:
        raise ApiError(500, "handler/hook non ammesso")
    return getattr(importlib.import_module(mod), fn)


def _args(ctx):
    for name, spec in ctx.ws.config.get("args", {}).items():
        key = spec.get("name", name)
        raw = {"body": ctx.body.get(key), "query": ctx.query.get(key), "path": ctx.path.get(key),
               "text": ctx.body.get("text")}[spec.get("from", "body")]
        if raw is not None and "regex" in spec:
            m = re.search(render(spec["regex"], ctx.vars()), str(raw), re.I)
            raw = m.group(1) if m else None
        if raw is None:
            if "default" in spec:
                raw = spec["default"]
            elif spec.get("required", True):
                raise ApiError(422, f"argomento mancante o non valido: {name}")
            else:
                continue
        try:
            ctx.args[name] = _CAST[spec.get("type", "str")](raw)
        except (ValueError, TypeError):
            raise ApiError(422, f"argomento non valido: {name}")


def _select(ctx):
    """Dispositivi su cui agire: ?serv=a,b (match esatto) e/o ?group=g; nessun filtro = tutti. Poi filtro per ruolo
    (rol_webservices, a livello di endpoint)."""
    split = lambda s: {c.strip() for c in str(s or "").split(",")} - {""}
    codes = split(ctx.path.get("serv") or ctx.query.get("serv") or ctx.body.get("serv"))
    groups = split(ctx.query.get("group"))
    return [e for e in ctx.ws.endpoints
            if (not (codes or groups) or e.svc.code in codes or e.svc.groups & groups)
            and (not ctx.user or not ctx.check_roles or ctx.gw.registry.can(ctx.ws, ctx.user.id_role, e))]


def _call(ctx, ep):
    v = ctx.vars(svc=ep.svc)
    try:
        method = ep.method.lower()
        kw = {"timeout": (ep.timeout_ms or ctx.ws.config.get("timeout_ms", 5000)) / 1000}
        if method in ("post", "put", "patch"):
            kw["payload"] = render(ep.payload_template if ep.payload_template is not None
                                   else ctx.ws.config.get("payload"), v)
        r = getattr(Request, method)(ep.svc.base_url.rstrip("/") + render(ep.path, v), **kw)
        data = r.json()
        return Result(ep.svc, r.status_code, data if isinstance(data, dict) else {"raw": r.text}, ep=ep)
    except Exception as e:
        log.warning("%s -> %s: %s", ctx.ws.code, ep.svc.code, e)
        return Result(ep.svc, 500, {}, error=str(e), ep=ep)


def _proxy(ctx):
    if not ctx.endpoints:
        raise ApiError(404, "nessun servizio disponibile per questa operazione")
    if ctx.ws.config.get("dispatch") == "serial":
        return [_call(ctx, e) for e in ctx.endpoints]
    with ThreadPoolExecutor(min(8, len(ctx.endpoints))) as ex:
        return list(ex.map(lambda e: _call(ctx, e), ctx.endpoints))


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception:
        log.exception("hook after fallito")


def execute(ctx):
    """args -> selezione -> pre -> (proxy | handler) -> per_result + template -> data -> aggregate -> after"""
    ws, reg = ctx.ws, ctx.gw.registry
    hook = lambda name: load(ws.config["hooks"][name]) if name in ws.config.get("hooks", {}) else None
    _args(ctx)
    ctx.endpoints = [] if ws.handler else _select(ctx)
    if (h := hook("pre")):
        h(ctx)
    results = load(ws.handler)(ctx) if ws.handler else _proxy(ctx)
    per = hook("per_result")
    for r in results:
        if per:
            per(ctx, r)
        v = ctx.vars(svc=r.svc, res=r.data, status=r.status, error=r.error)
        text, data = reg.response(ws.id, r.ep.id if r.ep else None, r.status)
        r.text = render(_DEFAULT_TEXT if text is None else text, v).strip()
        r.fragment = render(data, {**v, "text": r.text})

    if "data" in ws.config:
        data = render(ws.config["data"], ctx.vars(results=results))
    elif ws.handler:
        data = results[0].data if results else {}
    else:
        data = {r.svc.code: r.fragment for r in results if r.fragment is not None}
    ok = sum(r.status < 400 for r in results)
    out = {"status": "ok" if ok == len(results) else "partial" if ok else "ko",
           "text": "\n".join(r.text for r in results if r.text), "data": data,
           "http": 200 if any(r.svc for r in results) else (results[0].status if results else 200),
           "results": [{"service": r.svc.code, "status": r.status, "ok": r.status < 400} for r in results if r.svc]}
    if (h := hook("aggregate")):
        out = h(ctx, results, out) or out
    if (h := hook("after")):
        threading.Thread(target=_safe, args=(h, ctx, results, out), daemon=True).start()
    return out
