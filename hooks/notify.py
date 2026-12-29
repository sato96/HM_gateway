"""Notifiche verso il broker MQTT condiviso (quello gia' in par_parameters)."""
import logging
from HM_notification import Msg
from src.pipeline import Result

log = logging.getLogger("hm.hooks")
BROKER_PARAM = "URL_BROKER"      # par_parameters.code dell'URL del broker (es. mqtt://host:1883): cambialo se nel tuo DB ha un altro code
TOPIC = "/comunicationServ"


def publish(ctx, text, topic=TOPIC, to_sender=False):
    """Pubblica sul notifier lo stesso payload del vecchio Communications.broadcast."""
    rows = ctx.gw.db.query("SELECT value FROM par_parameters WHERE code=%s AND fl_deleted=0", (BROKER_PARAM,))
    if not rows:
        return log.warning("Parameter %s not found in par_parameters", BROKER_PARAM)
    r = Msg(ctx.body.get("service", ""), rows[0]["value"], topicDef=topic, text=text, sender=ctx.sender).sendMsg()
    
    #r = Request.post(rows[0]["value"], topic=topic, payload={
        #"text": text, "sender": ctx.sender, "toSender": to_sender, "service": ctx.body.get("service", "")})
    if r.status_code >= 400:
        log.warning("notifier: status %s", r.status_code)


def broadcast(ctx, results, out):
    """Hook `after` generico: manda il testo finale. ws.config.notify = {"topic": "/comunicationServ", "to_sender": false}"""
    cfg = ctx.ws.config.get("notify", {})
    publish(ctx, out["text"], cfg.get("topic", TOPIC), cfg.get("to_sender", False))


def comunications(ctx):
    print(ctx)

    cfg = ctx.ws.config.get("notify", {})
    publish(ctx, ctx.body.get("text"), cfg.get("topic", TOPIC), cfg.get("to_sender", False))
    return [Result(None, 200, {})]
