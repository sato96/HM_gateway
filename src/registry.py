import json, re, time
from types import SimpleNamespace as NS


def _j(v):
    return json.loads(v) if isinstance(v, (str, bytes, bytearray)) else v


def _rx(path):      # "/servizi/{serv}" -> regex con gruppo nominato
    p = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(path.rstrip("/") or "/"))
    return re.compile("^" + p + "$")


class Registry:
    """Route, catalogo e risposte in memoria. Si ricarica ogni `ttl` secondi o con load()."""
    def __init__(self, db, ttl=15):
        self.db, self.ttl = db, ttl
        self.load()

    def refresh(self):
        if time.time() - self.loaded > self.ttl:
            self.load()

    def load(self):
        q = self.db.query
        groups = {g["id"]: NS(**g) for g in q("SELECT id, code, description FROM ser_groups ORDER BY id")}
        svc = {r["id"]: NS(**r, groups=set()) for r in q(
            "SELECT s.id, s.code, s.description, a.code AS area, a.description AS area_description, p.value AS base_url "
            "FROM ser_services s LEFT JOIN ser_service_areas a ON a.id=s.id_area "
            "LEFT JOIN par_parameters p ON p.id=s.id_url AND p.fl_deleted=0 WHERE s.fl_deleted=0 ORDER BY s.id")}
        for r in q("SELECT id_group, id_service FROM ser_group_services WHERE fl_deleted=0"):
            if r["id_group"] in groups and r["id_service"] in svc:
                svc[r["id_service"]].groups.add(groups[r["id_group"]].code)

        ws = {r["id"]: NS(**{**r, "auth_required": bool(r["auth_required"]), "config": _j(r["config"]) or {}},
                          roles={}, labels={}, endpoints=[], rx=_rx(r["path"])) for r in q(
            "SELECT id, code, description, method, path, body_mode, handler, auth_required, config "
            "FROM ws_webservices WHERE fl_deleted=0 ORDER BY id")}
        for r in q("SELECT id_role, id_webservice, id_endpoint FROM rol_webservices"):
            w = ws.get(r["id_webservice"])
            if not w:
                continue
            if r["id_endpoint"] is None:
                w.roles[r["id_role"]] = None                      # None = tutti i dispositivi del web service
            elif w.roles.get(r["id_role"], set()) is not None:
                w.roles.setdefault(r["id_role"], set()).add(r["id_endpoint"])
        for r in q("SELECT id_webservice, code, description FROM ws_labels WHERE fl_deleted=0"):
            if r["id_webservice"] in ws:
                ws[r["id_webservice"]].labels[r["code"]] = r["description"]
        for r in q("SELECT id, id_webservice, id_service, method, path, payload_template, timeout_ms "
                   "FROM ws_endpoints WHERE fl_deleted=0 ORDER BY id"):
            if r["id_webservice"] in ws and r["id_service"] in svc:
                ws[r["id_webservice"]].endpoints.append(
                    NS(**{**r, "payload_template": _j(r["payload_template"])}, svc=svc[r["id_service"]]))

        # i path statici vincono su quelli con {param}
        routes = sorted(((w.method, w.rx, w) for w in ws.values()), key=lambda t: "(?P<" in t[1].pattern)
        responses = {(r["id_webservice"], r["id_endpoint"], r["status_code"]): (r["text_template"], _j(r["data_template"]))
                     for r in q("SELECT id_webservice, id_endpoint, status_code, text_template, data_template "
                                "FROM ws_responses WHERE fl_deleted=0")}
        self.s = NS(groups=list(groups.values()), services=list(svc.values()), webservices=list(ws.values()),
                    routes=routes, responses=responses)
        self.loaded = time.time()

    def match(self, method, path):
        path = path.rstrip("/") or "/"
        for m, rx, w in self.s.routes:
            hit = m == method and rx.match(path)
            if hit:
                return w, hit.groupdict()

    def by_code(self, code):
        return next((w for w in self.s.webservices if w.code == code), None)

    def can(self, ws, id_role, ep=None):
        """Il ruolo puo' usare il web service (e, se indicato, quell'endpoint)?
        rol_webservices: riga con id_endpoint NULL = tutti i dispositivi; righe con id_endpoint = solo quelli."""
        if id_role not in ws.roles:
            return False
        only = ws.roles[id_role]
        return ep is None or only is None or ep.id in only

    def response(self, ws_id, ep_id, status):
        """Campo per campo, il piu' specifico vince: (endpoint,status) > (endpoint,*) > (ws,status) > (ws,*)"""
        text = data = None
        for key in ((ws_id, ep_id, status), (ws_id, ep_id, None), (ws_id, None, status), (ws_id, None, None)):
            t, d = self.s.responses.get(key, (None, None))
            text = t if text is None else text
            data = d if data is None else data
        return text, data
