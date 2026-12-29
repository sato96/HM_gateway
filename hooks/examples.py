"""Esempi di logica custom. Ogni funzione si collega a un web service con una stringa nel DB:
    ws_webservices.config = {"hooks": {"pre": "hooks.examples:max_degrees", ...}}
    ws_webservices.handler = "hooks.examples:ronda"        (handler interamente tuo: sostituisce la chiamata ai dispositivi)

Cosa ricevono (tutto sincrono, girano nel threadpool):
    ctx.user        User(id, chat_id, username, id_role, role_code) | None
    ctx.sender      chat_id dell'utente autenticato
    ctx.body        body JSON gia' parsato (dict)          ctx.query   query string (dict)
    ctx.path        parametri nel path (dict)              ctx.args    argomenti estratti da config.args
    ctx.ws          il web service: .code .config .labels .endpoints
    ctx.endpoints   dispositivi selezionati (liste modificabili in `pre`)
    ctx.gw          .db (MysqlConnector) .registry .auth
    ctx.token       token Bearer della richiesta
    ctx.invoke(code, query=None, body=None)   chiama un altro web service -> dict `out`
    Result          .svc (.code .description .area ...) .status .data (JSON del device) .error .text .fragment
    out             {"status": ok|partial|ko, "text", "data", "http", "results"}
Per interrompere: raise ApiError(codice_http, "messaggio").
"""
import logging
from gateway.pipeline import ApiError, Result
from hooks.notify import publish

log = logging.getLogger("hm.hooks")


# --- pre(ctx): valida o modifica prima di toccare i dispositivi --------------------------------
def max_degrees(ctx):
    limit = ctx.ws.config.get("max_deg", 360)               # parametro letto dalla config nel DB
    if abs(ctx.args["deg"]) > limit:
        raise ApiError(422, f"massimo {limit} gradi per comando")


# --- per_result(ctx, result): elabora la risposta di UN dispositivo prima del template ---------
def normalize_degrees(ctx, result):
    raw = result.data.get("response")
    if isinstance(raw, (int, float)):
        result.data["normalized"] = raw % 360               # disponibile nel template come {{res.normalized}}


# --- aggregate(ctx, results, out): elabora l'insieme delle risposte prima dell'invio ----------
def photo_summary(ctx, results, out):
    failed = [r.svc.code for r in results if r.status >= 400]
    out["text"] = f"{len(results) - len(failed)}/{len(results)} foto ricevute\n" + out["text"]
    out["data"]["failed"] = failed


# --- after(ctx, results, out): effetti collaterali DOPO la risposta (thread in background) ----
def notify_failures(ctx, results, out):
    failed = [r.svc.code for r in results if r.status >= 400]
    if failed:
        publish(ctx, "Errore su: " + ", ".join(failed))


# --- handler interamente custom: combina altri web service ------------------------------------
def ronda(ctx):
    q = {"group": ctx.query["group"]} if ctx.query.get("group") else {}
    foto = ctx.invoke("photo", query=q)
    pos = ctx.invoke("getdeg")
    return [Result(None, 200, {"photo_status": foto["status"], "photo_text": foto["text"],
                               "images": foto["data"].get("images", []), "motor_text": pos["text"]})]
