import json, logging, os

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from HM_db_connector import MysqlConnector
from HM_response import MsgResponse

from .auth import Auth
from .pipeline import ApiError, Ctx, execute
from .registry import Registry

log = logging.getLogger("hm.gateway")



class Gateway:
    def __init__(self, db):
        self.db, self.auth, self.registry = db, Auth(db), Registry(db)


def handle(gw, method, path, query, raw, authorization):
    try:
        gw.registry.refresh()
        found = gw.registry.match(method, path)
        if not found:
            raise ApiError(404, "operazione non trovata")
        ws, params = found
        user = gw.auth.user(authorization)
        if ws.auth_required and not user:
            raise ApiError(401, "autenticazione richiesta")
        if ws.auth_required and user.id_role not in ws.roles:       # default-deny: nessun ruolo configurato = nessun accesso
            raise ApiError(403, "operazione non consentita")
        body = {}
        if ws.body_mode == "json":
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = None
            if not isinstance(body, dict):
                raise ApiError(400, "body JSON non valido")
        out = execute(Ctx(gw, ws, user, body, query, params, Auth.token(authorization)))
        return MsgResponse(out["status"], out["data"], response=out["text"], status_code=out["http"],
                           extra={"results": out["results"]} if out["results"] else None)
    except ApiError as e:
        return MsgResponse("ko", {}, response=e.msg, status_code=e.code)
    except Exception:
        log.exception("errore non gestito")
        return MsgResponse("ko", {}, response="errore interno", status_code=500)


def create_app(db=None):
    db = db or MysqlConnector(os.getenv("HM_DB_HOST", "127.0.0.1"), os.getenv("HM_DB_NAME", "hm"),
                              os.getenv("HM_DB_USER", "hm"), os.getenv("HM_DB_PASS", "hm"),
                              pool_size=int(os.getenv("HM_DB_POOL", "10")))
    gw = Gateway(db)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def gateway(full_path: str, request: Request):
        resp = await run_in_threadpool(handle, gw, request.method, "/" + full_path, dict(request.query_params),
                                       await request.body(), request.headers.get("authorization"))
        return resp.fastapi_response()

    return app


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HM_GATEWAY_HOST", "0.0.0.0")
    port = int(os.getenv("HM_GATEWAY_PORT", "8080"))

    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        log_level="info"
    )