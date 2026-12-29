**HM_gateway**  
   
Gateway FastAPI guidato dal DB, costruito sulle librerie HM (HM_requests, HM_response, HM_db_connector >= 0.2.0).  
**Avvio**  
pip install -r requirements.txt  
**sul tuo database (dopo mysqldump), nell'ordine:**  
**migrations/000_rename_old.sql   rinomina le vecchie ws\_\* in \*\_old**  
**migrations/001_gateway.sql      crea le tabelle nuove (usr_users.role e' gia' l'id del ruolo: non si tocca)**  
**migrations/002_example_start.sql esempio completo: POST /start (legge i messaggi dalle tabelle \*\_old)**  
**seed.sql = dati di esempio solo per sviluppo/test**  
HM_DB_HOST=... HM_DB_NAME=hm HM_DB_USER=... HM_DB_PASS=... uvicorn gateway.main:create_app --factory --port 8000  
   
 pytest tests          # MySQL/MariaDB (utente hm/hm) + mysql client; mosquitto per il test delle notifiche  
**Rotte di serie (tutte modificabili in ws_webservices)**  
  
|  |  |  
| - | - |  
| **Path** |  **Cosa fa** |  
| POST /auth/login  {"chat_id": ".."} |  token opaco (nel DB solo lo sha256) |  
| GET /servizi  \[?group= ?area= ?op=\] |  elenco dispositivi visibili al ruolo |  
| GET /servizi?serv=X  oppure /servizi/X |  web service di quel dispositivo |  
| GET /gruppi |  elenco gruppi |  
| GET /gruppi?group=X \[&ws=1\] |  operazioni del gruppo (con i dispositivi che le implementano) \[+ dispositivi\] |  
| qualsiasi operazione proxy  \[?serv=a,b ?group=g\] |  fan-out sui dispositivi selezionati; filtro vuoto = tutti |  
  
   
**Web service senza dispositivi**  
Con `handler` valorizzato il web service non usa `ws_endpoints`: legge/scrive dati di sistema (es. `/utenti`, `/parametri`,  
   
 in futuro POST/PUT di configurazioni). Il ruolo si dà con una riga di `rol_webservices` con `id_endpoint` NULL.  
   
 Il catalogo `/servizi` mostra solo i dispositivi con almeno un'operazione disponibile per il ruolo.  
**Aggiungere una funzione**  
1. riga in `ws_webservices` (path, metodo, body_mode, handler opzionale, config: args/payload/hooks)  
2. una riga in `ws_endpoints` per ogni dispositivo che la implementa (path/metodo/payload verso il device)  
3. template in `ws_responses` (risoluzione: endpoint+status > endpoint > ws+status > ws)  
4. ruoli in `rol_webservices`: `id_endpoint` NULL = tutti i dispositivi del web service, altrimenti solo quelli indicati (per inibire un dispositivo a un ruolo non dargli l'endpoint)  
5. `POST /system/reload` (oppure attendi 15 s)  
   
 I path dei front end esistenti si impostano direttamente in `ws_webservices.path` (anche con parametri: `/servizi/{serv}`).  
**Template**  
Jinja2 in sandbox. Variabili: `ctx.sender`, `ctx.query`, `ctx.body`, `args.*`, `labels.*`, `svc.*`  
   
 (code, description, area), `res.*` (JSON del device), `status`, `error`, `text` (solo in data_template).  
   
 Nei JSON (payload, data) una stringa che e' solo `{{ expr }}` mantiene il tipo (int, lista...).  
**Logica custom**  
Vedi `hooks/examples.py` (cosa ricevono gli hook e un esempio per ciascuno):  
   
 pre, per_result, aggregate, after, e handler interamente custom (`ws_webservices.handler = "hooks.modulo:funzione"`;  
   
 `handler` NULL = il gateway chiama i dispositivi). Dal DB si possono referenziare solo `hooks.*` e `gateway.internal`.  
**Esito verso il front end**  
Envelope storico `{status, response, data}` + `results: [{service, status, ok}]`.  
   
 `status` = ok | partial | ko; HTTP 200 se almeno un dispositivo e' stato interpellato.  
**Script di gruppo (sequenze)**  
Un web service con `handler = 'gateway.internal:sequence'` esegue in ordine altri web service (vedi `panoramica` in seed.sql):  
{"on_error": "stop",                                   -- "continue" per eseguirli tutti comunque  
   
 "query": {"group": "sala"},                           -- opzionale: aggiunta a ogni step  
   
 "args": {"gradi": {"from": "query", "type": "int", "default": 90}},  
   
 "steps": \[{"ws": "tozero"}, {"ws": "photo"},  
   
 {"ws": "rotate", "body": {"text": "ruota {{args.gradi}}"}, "wait": 2},   -- wait = secondi di pausa dopo lo step  
   
 {"ws": "photo"}\]}  
- `?group=` e `?serv=` della richiesta passano a tutti gli step: lo stesso script vale per qualsiasi gruppo che abbia quei dispositivi.  
- Per uno script legato a un gruppo fisso: `"query": {"group": "sala"}` nella config (e un'altra riga di ws_webservices per ogni gruppo).  
- Ogni step e' un web service completo (dispositivi, template, hook). Il ruolo richiesto e' quello della sequenza.  
- Con logica condizionale (se... allora) usa un handler Python con `ctx.invoke(...)`, vedi `hooks/examples.py:ronda`.  
   
 **Contributing**  
   
 Feel free to open issues or submit pull requests.  
   
 **License**  
   
 [MIT License](LICENSE "LICENSE")  
