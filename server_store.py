"""
server_store.py — Persistance (SQLite), jetons signés et classement Elo du serveur
==================================================================================
Stdlib uniquement. Utilisé par server.py ; peut aussi servir en ligne de commande :
    python server.py --leaderboard 10

  Store        : base SQLite thread-safe (joueurs, parties classées, tournois), schéma versionné
  TokenSigner  : jetons de session signés HMAC-SHA256 (« pseudo + expiration »)
  elo_update() : calcul Elo pur (K=32, départ 1200)
"""
import base64
import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import threading
import time

logger = logging.getLogger("chess.store")

ELO_START = 1200
ELO_K = 32
SCHEMA_VERSION = 1

# Migrations : version cible -> instructions SQL. Ajouter une entrée pour chaque évolution du schéma.
_MIGRATIONS = {
    1: [
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        """CREATE TABLE players (
               key TEXT PRIMARY KEY,           -- pseudo en minuscules (identité)
               name TEXT NOT NULL,             -- dernier pseudo affiché
               elo INTEGER NOT NULL DEFAULT 1200,
               games INTEGER NOT NULL DEFAULT 0,
               wins INTEGER NOT NULL DEFAULT 0,
               losses INTEGER NOT NULL DEFAULT 0,
               draws INTEGER NOT NULL DEFAULT 0,
               created REAL NOT NULL,
               last_seen REAL NOT NULL)""",
        "CREATE INDEX idx_players_elo ON players (elo DESC)",
        """CREATE TABLE games (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               ts REAL NOT NULL,
               white TEXT NOT NULL, black TEXT NOT NULL,
               result TEXT NOT NULL, reason TEXT,
               white_elo_before INTEGER, black_elo_before INTEGER, delta INTEGER)""",
        """CREATE TABLE tournaments (
               code TEXT PRIMARY KEY,
               state TEXT NOT NULL,            -- JSON (Tournament.to_dict)
               updated REAL NOT NULL)""",
    ],
}


def expected_score(ra, rb):
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


def elo_update(ra, rb, result, k=ELO_K):
    """result : 'white' (A gagne) | 'black' (B gagne) | 'draw'.
    Retourne (nouveau_ra, nouveau_rb, delta_a). Somme nulle : delta_b = -delta_a."""
    sa = {"white": 1.0, "black": 0.0, "draw": 0.5}[result]
    delta = int(round(k * (sa - expected_score(ra, rb))))
    return ra + delta, rb - delta, delta


# ══════════════════════════════════════════════════════════════════════════
#  Jetons de session
# ══════════════════════════════════════════════════════════════════════════
def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(txt):
    return base64.urlsafe_b64decode(txt + "=" * (-len(txt) % 4))


class TokenSigner:
    """Jeton = base64url(JSON{k: identité, e: expiration}) + "." + base64url(HMAC-SHA256)."""

    def __init__(self, secret, clock=time.time, ttl=30 * 86400):
        if isinstance(secret, str):
            secret = secret.encode()
        if not secret:
            raise ValueError("secret vide")
        self._secret = secret
        self.clock = clock
        self.ttl = ttl

    def _sig(self, payload):
        return hmac.new(self._secret, payload, hashlib.sha256).digest()

    def issue(self, key):
        payload = json.dumps({"k": key, "e": int(self.clock() + self.ttl)},
                             separators=(",", ":")).encode()
        return _b64(payload) + "." + _b64(self._sig(payload))

    def verify(self, token):
        """Retourne l'identité (key) si le jeton est authentique et non expiré, sinon None."""
        try:
            p64, s64 = str(token).split(".", 1)
            payload = _unb64(p64)
            if not hmac.compare_digest(_unb64(s64), self._sig(payload)):
                return None
            data = json.loads(payload)
            if not isinstance(data, dict) or float(data["e"]) < self.clock():
                return None
            key = data["k"]
            return key if isinstance(key, str) and key else None
        except (ValueError, KeyError, TypeError):
            logger.debug("jeton illisible", exc_info=True)
            return None


# ══════════════════════════════════════════════════════════════════════════
#  Base SQLite
# ══════════════════════════════════════════════════════════════════════════
class Store:
    def __init__(self, path=":memory:", clock=time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.RLock()
        # une seule connexion partagée, protégée par _lock (accès thread-safe)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        if path != ":memory:":
            try:
                self._db.execute("PRAGMA journal_mode=WAL")
            except sqlite3.Error:
                logger.warning("WAL indisponible pour %s", path, exc_info=True)
        self._migrate()

    # -- schéma
    def _migrate(self):
        with self._lock:
            cur = self._db.execute("PRAGMA user_version").fetchone()[0]
            if cur > SCHEMA_VERSION:
                raise RuntimeError(f"Base {self.path} trop récente (schéma {cur} > {SCHEMA_VERSION})")
            for v in range(cur + 1, SCHEMA_VERSION + 1):
                self._db.execute("BEGIN")
                try:
                    for sql in _MIGRATIONS[v]:
                        self._db.execute(sql)
                    self._db.execute(f"PRAGMA user_version = {v}")
                    self._db.execute("COMMIT")
                except sqlite3.Error:
                    self._db.execute("ROLLBACK")
                    logger.exception("migration du schéma vers v%d échouée", v)
                    raise
                logger.info("base %s migrée en v%d", self.path, v)

    def schema_version(self):
        with self._lock:
            return self._db.execute("PRAGMA user_version").fetchone()[0]

    def close(self):
        with self._lock:
            try:
                self._db.close()
            except sqlite3.Error:
                logger.warning("fermeture de la base", exc_info=True)

    # -- méta / secret
    def get_meta(self, key, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return row["value"] if row else default

    def set_meta(self, key, value):
        with self._lock:
            self._db.execute("INSERT INTO meta(key,value) VALUES(?,?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def get_or_create_secret(self):
        """Secret de signature des jetons, généré une fois puis persisté."""
        with self._lock:
            sec = self.get_meta("secret")
            if not sec:
                sec = secrets.token_hex(32)
                self.set_meta("secret", sec)
            return sec

    # -- joueurs
    def touch_player(self, key, name):
        """Crée le joueur au besoin (Elo 1200) et renvoie sa fiche (dict)."""
        now = self.clock()
        with self._lock:
            self._db.execute(
                "INSERT INTO players(key,name,elo,created,last_seen) VALUES(?,?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET name=excluded.name, last_seen=excluded.last_seen",
                (key, name, ELO_START, now, now))
            return dict(self._db.execute("SELECT * FROM players WHERE key=?", (key,)).fetchone())

    def get_player(self, key):
        with self._lock:
            row = self._db.execute("SELECT * FROM players WHERE key=?", (key,)).fetchone()
            return dict(row) if row else None

    def get_elo(self, key):
        p = self.get_player(key)
        return p["elo"] if p else ELO_START

    def record_game(self, white, black, result, reason=""):
        """Enregistre une partie classée et met à jour les deux Elo (une transaction).
        white / black : (key, name). Retourne {'white': {...}, 'black': {...}} avec
        elo (nouveau), before, delta."""
        wk, wn = white
        bk, bn = black
        with self._lock:
            self.touch_player(wk, wn)
            self.touch_player(bk, bn)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                rw = self._db.execute("SELECT elo FROM players WHERE key=?", (wk,)).fetchone()["elo"]
                rb = self._db.execute("SELECT elo FROM players WHERE key=?", (bk,)).fetchone()["elo"]
                nw, nb, delta = elo_update(rw, rb, result)
                col = {"white": ("wins", "losses"), "black": ("losses", "wins"),
                       "draw": ("draws", "draws")}[result]
                self._db.execute(f"UPDATE players SET elo=?, games=games+1, {col[0]}={col[0]}+1 WHERE key=?",
                                 (nw, wk))
                self._db.execute(f"UPDATE players SET elo=?, games=games+1, {col[1]}={col[1]}+1 WHERE key=?",
                                 (nb, bk))
                self._db.execute("INSERT INTO games(ts,white,black,result,reason,white_elo_before,"
                                 "black_elo_before,delta) VALUES(?,?,?,?,?,?,?,?)",
                                 (self.clock(), wk, bk, result, reason, rw, rb, delta))
                self._db.execute("COMMIT")
            except sqlite3.Error:
                self._db.execute("ROLLBACK")
                raise
            return {"white": {"elo": nw, "before": rw, "delta": delta},
                    "black": {"elo": nb, "before": rb, "delta": -delta}}

    def leaderboard(self, n=10):
        n = max(1, min(int(n), 100))
        with self._lock:
            rows = self._db.execute(
                "SELECT name,elo,games,wins,losses,draws FROM players WHERE games>0 "
                "ORDER BY elo DESC, games DESC, name LIMIT ?", (n,)).fetchall()
            return [dict(r) for r in rows]

    def rank_of(self, key):
        """Rang (1 = meilleur) parmi les joueurs ayant joué, ou None."""
        with self._lock:
            me = self._db.execute("SELECT elo,games FROM players WHERE key=?", (key,)).fetchone()
            if not me or not me["games"]:
                return None
            return 1 + self._db.execute(
                "SELECT COUNT(*) FROM players WHERE games>0 AND elo>?", (me["elo"],)).fetchone()[0]

    # -- tournois
    def save_tournament(self, code, state):
        with self._lock:
            self._db.execute("INSERT INTO tournaments(code,state,updated) VALUES(?,?,?) "
                             "ON CONFLICT(code) DO UPDATE SET state=excluded.state, updated=excluded.updated",
                             (code, json.dumps(state, ensure_ascii=False), self.clock()))

    def delete_tournament(self, code):
        with self._lock:
            self._db.execute("DELETE FROM tournaments WHERE code=?", (code,))

    def load_tournaments(self):
        with self._lock:
            rows = self._db.execute("SELECT code,state FROM tournaments").fetchall()
        out = []
        for r in rows:
            try:
                out.append(json.loads(r["state"]))
            except ValueError:
                logger.exception("tournoi %s illisible en base : ignoré", r["code"])
        return out
