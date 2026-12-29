"""Script tuoi: ws_webservices.handler = 'hooks.scenes:<funzione>'. Ricevono ctx e ritornano una lista di Result.
ctx.step(codice_ws, body=None, query=None) esegue un web service e non solleva mai; r.status < 400 = riuscito.
Il testo finale e' quello dei template del web service (qui '{{res.text}}': il testo di ogni step)."""
import time


def panoramica(ctx):
    """Zero, foto, poi due volte: ruota + foto. Si ferma se uno step fallisce. ?group=sala&gradi=30"""
    gradi, res = int(ctx.query.get("gradi", 90)), []

    def run(code, body=None):
        res.append(ctx.step(code, body))
        return res[-1].status < 400

    if run("tozero"):
        run("photo")
        for _ in range(2):
            if not (run("rotate", {"text": f"ruota {gradi}"}) and run("photo")):
                break
            time.sleep(0)            # qui una pausa vera, es. time.sleep(2), se il motore non e' sincrono
    return res
