"""Handler di serie (ws_webservices.handler = 'gateway.internal:<funzione>'). Prendono ctx, ritornano [Result].
Producono dati; il testo lo rende il template in ws_responses."""
import time

from .pipeline import ApiError, Result, render

_TRUE = ("1", "true", "yes", "si", "on")
_brief = lambda s: {k: v for k, v in s.items() if k != "operations"}


def login(ctx):
    token = ctx.gw.auth.login(str(ctx.body["chat_id"]))
    if not token:
        raise ApiError(401, "credenziali non valide")
    return [Result(None, 200, {"token": token, "expires_in": ctx.gw.auth.ttl * 60})]


def logout(ctx):
    ctx.gw.auth.logout(ctx.token)
    return [Result(None, 200, {})]


def reload(ctx):
    ctx.gw.registry.load()
    return [Result(None, 200, {"webservices": len(ctx.gw.registry.s.webservices)})]


def _catalog(ctx):
    """Dispositivi con almeno un'operazione disponibile per questo ruolo, ciascuno con le sue operazioni."""
    reg, role, ops = ctx.gw.registry, ctx.user.id_role, {}
    for w in reg.s.webservices:
        for e in (w.endpoints if not w.handler else []):
            if reg.can(w, role, e):
                ops.setdefault(e.svc.id, []).append(
                    {"code": w.code, "description": w.description, "method": w.method, "path": w.path})
    return [{"code": s.code, "description": s.description, "area": s.area, "area_description": s.area_description,
             "groups": sorted(s.groups), "operations": ops[s.id]} for s in reg.s.services if s.id in ops]


def services(ctx):
    """/servizi [?group= ?area= ?op=]  elenco  |  /servizi?serv=X o /servizi/X  web service di quel dispositivo"""
    cat, serv = _catalog(ctx), ctx.path.get("serv") or ctx.query.get("serv")
    if serv:
        s = next((x for x in cat if x["code"] == serv), None)
        if not s:
            raise ApiError(404, "servizio non trovato")
        return [Result(None, 200, {"service": _brief(s), "operations": s["operations"]})]
    g, a, op = (ctx.query.get(k) for k in ("group", "area", "op"))
    out = [_brief(s) for s in cat if (not g or g in s["groups"]) and (not a or s["area"] == a)
           and (not op or op in [o["code"] for o in s["operations"]])]
    return [Result(None, 200, {"count": len(out), "services": out})]


def groups(ctx):
    """/gruppi  elenco  |  /gruppi?group=X  operazioni (con i dispositivi che le implementano) + dispositivi  |  &ws=1 solo operazioni"""
    cat, code = _catalog(ctx), ctx.query.get("group")
    glist = ctx.gw.registry.s.groups
    if not code:
        return [Result(None, 200, {"groups": [{"code": g.code, "description": g.description,
                                               "devices": sum(g.code in s["groups"] for s in cat)} for g in glist]})]
    g = next((x for x in glist if x.code == code), None)
    if not g:
        raise ApiError(404, "gruppo non trovato")
    members, ops = [s for s in cat if code in s["groups"]], {}
    for s in members:
        for o in s["operations"]:
            ops.setdefault(o["code"], {**o, "devices": []})["devices"].append(s["code"])
    data = {"group": {"code": g.code, "description": g.description}, "operations": list(ops.values())}
    if str(ctx.query.get("ws", "")).lower() not in _TRUE:
        data["devices"] = [_brief(s) for s in members]
    return [Result(None, 200, data)]


def sequence(ctx):
    """Script lineare da config: handler = 'gateway.internal:sequence'
    config = {"on_error": "stop" (default) | "continue", "query": {...},
              "steps": [{"ws": "rotate", "body": {"text": "ruota {{args.gradi}}"}, "query": {...}, "wait": 2}, ...]}
    body/query degli step accettano i template. Per logica piu' complessa scrivi un handler Python (hooks/scenes.py)."""
    cfg, v, results = ctx.ws.config, ctx.vars(), []
    steps = cfg.get("steps", [])
    for i, st in enumerate(steps):
        r = ctx.step(st["ws"], render(st.get("body", {}), v),
                     {**render(cfg.get("query", {}), v), **render(st.get("query", {}), v)})
        results.append(r)
        if r.status >= 400 and cfg.get("on_error", "stop") == "stop":
            break
        if st.get("wait") and i < len(steps) - 1:
            time.sleep(st["wait"])
    return results


# ---- web service che non parlano con dispositivi: leggono (o scrivono) dati di sistema ----
def users(ctx):
    """GET /utenti. Mai token ne' altri segreti."""
    rows = ctx.gw.db.query("SELECT u.id, u.username, u.chat_id, r.code AS role FROM usr_users u "
                           "LEFT JOIN rol_roles r ON r.id=u.role WHERE u.fl_deleted=0 ORDER BY u.id")
    return [Result(None, 200, {"count": len(rows), "users": rows})]


def parameters(ctx):
    """GET /parametri. Solo per ruoli fidati: i valori possono contenere URL/credenziali."""
    rows = ctx.gw.db.query("SELECT code, description, value FROM par_parameters WHERE fl_deleted=0 ORDER BY id")
    return [Result(None, 200, {"parameters": rows})]
