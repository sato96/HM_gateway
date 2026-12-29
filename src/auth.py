import hashlib, secrets
from types import SimpleNamespace


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    """Token opaco casuale (nel DB solo lo sha256), scadenza scorrevole, durata massima."""
    def __init__(self, db, ttl=15, max_hours=12):
        self.db, self.ttl, self.max_hours = db, ttl, max_hours

    @staticmethod
    def token(header):
        h = header or ""
        return h[7:].strip() if h.lower().startswith("bearer ") else None

    def login(self, chat_id):
        u = self.db.query("SELECT id FROM usr_users WHERE chat_id=%s AND fl_deleted=0", (chat_id,))
        if not u:
            return None
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO usr_sessions (id_user, token_hash, expires_at) "
                        "VALUES (%s,%s, NOW() + INTERVAL %s MINUTE)", (u[0]["id"], _hash(token), self.ttl))
        self.db.execute("DELETE FROM usr_sessions WHERE expires_at < NOW()")
        return token

    def logout(self, token):
        self.db.execute("DELETE FROM usr_sessions WHERE token_hash=%s", (_hash(token),))

    def user(self, header):
        """Utente della sessione (id, chat_id, username, id_role, role_code) o None."""
        token = self.token(header)
        if not token:
            return None
        h = _hash(token)
        rows = self.db.query(
            "SELECT u.id, u.chat_id, u.username, u.role AS id_role, r.code AS role_code "
            "FROM usr_sessions s JOIN usr_users u ON u.id=s.id_user AND u.fl_deleted=0 "
            "JOIN rol_roles r ON r.id=u.role "
            "WHERE s.token_hash=%s AND s.expires_at > NOW() AND s.created_at > NOW() - INTERVAL %s HOUR",
            (h, self.max_hours))
        if rows:                    # estende la scadenza, al massimo una volta al minuto
            self.db.execute("UPDATE usr_sessions SET expires_at = NOW() + INTERVAL %s MINUTE "
                            "WHERE token_hash=%s AND expires_at < NOW() + INTERVAL %s MINUTE", (self.ttl, h, self.ttl - 1))
        return SimpleNamespace(**rows[0]) if rows else None
