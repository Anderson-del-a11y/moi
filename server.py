"""
server.py — Serveur en ligne pour le jeu d'échecs
=================================================
Usage :
    python server.py [--port 5555]

Fonctionnalités
  - Partie rapide      : appariement automatique avec le prochain joueur
  - Partie à 2         : on crée une salle (code à 4 caractères, publique ou privée),
                         l'ami la rejoint via la liste ou en tapant le code
  - Tournoi            : un joueur crée le tournoi (4, 8 ou 16 places), les autres le
                         rejoignent, l'hôte le lance -> élimination directe (tableau)
  - Ancien protocole   : un client qui envoie {"type":"join"} sans "lobby" est apparié
                         automatiquement comme avant (les anciennes versions marchent encore)

Protocole : JSON, un message par ligne (terminé par \\n), sur TCP (TLS si le serveur le propose).

  Client -> Serveur
    {"type":"join","name":"Ana","lobby":true,"token":"...","resume":true}
                                                    connexion. token : jeton reçu à la connexion
                                                    précédente (reprise de session / pseudo protégé) ;
                                                    resume : le client sait reprendre une partie
                                                    (délai de grâce à la déconnexion)
    {"type":"list"}                                 parties et tournois ouverts
    {"type":"quick"}                                partie rapide
    {"type":"create_room","public":true,"color":"random|white|black"}
    {"type":"join_room","code":"K7QF"}
    {"type":"cancel"}                               quitte la file / ferme sa salle d'attente
    {"type":"leave_room"}                           quitte la salle (partie finie)
    {"type":"t_create","name":"Coupe","max":8,"public":true}
    {"type":"t_join","code":"AB12"}
    {"type":"t_start"}                              (hôte) lance le tournoi, min. 3 joueurs
    {"type":"t_get"}                                demande l'état du tournoi
    {"type":"t_ready"}                              prêt pour mon prochain match
    {"type":"t_leave"}
    {"type":"leaderboard","n":10}                   top N du classement Elo
    {"type":"sync"}                                 redemande la position (réponse : resync)
    {"type":"move","data":{...}} {"type":"chat","text":"..."} {"type":"resign"}
    {"type":"game_over","result":"white|black|draw"}   (mat / pat rapporté par chaque client)
    {"type":"pong"}

  Serveur -> Client
    {"type":"lobby","name":"Ana","online":12,"token":"...","resumed":false,"grace":45,"elo":1200}
    {"type":"rooms","rooms":[{"code","host"}],"tournaments":[{"code","name","host","n","max"}]}
    {"type":"room_created","code":"K7QF","public":true}
    {"type":"waiting"}  {"type":"cancelled"}  {"type":"error","msg":"...","code":"..."}
         codes : invalid_token, name_taken, name_registered, replaced, rate_limited, legacy_refused
    {"type":"welcome","color":"white","opponent":"Bob","label":"TOURNOI · FINALE","elo":1200,"opponent_elo":1210}
    {"type":"start"}
    {"type":"move",...} {"type":"chat",...}
    {"type":"resign","color":"white","reason":"resign|disconnect|timeout|leave"}
    {"type":"opponent_disconnected","name":"Bob","grace":45}   l'adversaire a perdu la connexion
    {"type":"opponent_reconnected","name":"Bob"}
    {"type":"resync","color","opponent","label","turn","moves":[...],"board":[[[color,type]|null]],
       "promo":null,"elo","opponent_elo"}      position complète après une reconnexion (ou « sync »)
    {"type":"game_result","result":"white|black|draw","reason":"..."}   partie finie pendant l'absence
    {"type":"rating","elo":1216,"before":1200,"delta":16,"result":"win|loss|draw","opponent","opponent_elo"}
    {"type":"leaderboard","top":[{"rank","name","elo","games","wins","losses","draws"}],
       "me":{"name","elo","rank"}}
    {"type":"tournament","code":...,"status":"lobby|running|finished","players":[...],
       "rounds":[[{"a","b","winner","state","reason"}]],"champion":...,"me":{...}}
    {"type":"tournament_closed","reason":"..."}
    {"type":"ping"}

Configuration (variables d'environnement) : voir ONLINE.md / DEPLOIEMENT.md
  CHESS_DB, CHESS_SECRET, CHESS_TLS_CERT, CHESS_TLS_KEY, CHESS_ALLOW_PLAINTEXT, CHESS_GRACE,
  CHESS_RESTORE_GRACE, CHESS_TOKEN_TTL, CHESS_ALLOW_LEGACY, CHESS_STRICT_NAMES, CHESS_RATE_*,
  CHESS_MAX_CONN_PER_IP, CHESS_LOG_LEVEL
"""

import argparse
import json
import logging
import os
import queue
import random
import socket
import sqlite3
import ssl
import threading
import time

from rules import Position, PROMOTION_TYPES
from server_store import Store, TokenSigner, ELO_START

logger = logging.getLogger("chess.server")


def _env_num(name, default, cast=float):
    try:
        return cast(os.environ.get(name, default))
    except ValueError:
        logger.warning("variable %s invalide (%r) : valeur par défaut %r", name, os.environ.get(name), default)
        return default


def _env_flag(name, default):
    return os.environ.get(name, "1" if default else "0").strip().lower() in ("1", "true", "yes", "oui", "on")


DEFAULT_PORT   = 5555
DEFAULT_DB     = "chess_server.db"
PING_INTERVAL  = 15      # secondes entre deux pings
IDLE_TIMEOUT   = 90      # un client muet depuis si longtemps est déconnecté
READY_TIMEOUT  = 120     # tournoi : délai pour se présenter à son match
MOVE_TIMEOUT   = 180     # tournoi : délai maximum pour jouer un coup
REPORT_GRACE   = 6       # attente du 2e rapport de fin de partie (mat / pat)
MAX_LINE       = 16384   # taille maximale d'un message reçu
MAX_ROOMS      = 300
MAX_TOURNAMENTS = 60
MIN_PLAYERS    = 3
MAX_ILLEGAL    = 5       # coups refusés avant forfait automatique du joueur fautif
TOURNAMENT_SIZES = (4, 8, 16)
CODE_ALPHABET  = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

# -- reconnexion / sécurité (surchargeables par variables d'environnement)
RECONNECT_GRACE = _env_num("CHESS_GRACE", 45)            # s : délai pour revenir dans une partie
RESTORE_GRACE   = _env_num("CHESS_RESTORE_GRACE", 120)   # s : délai laissé aux inscrits d'un tournoi restauré
TOKEN_TTL       = _env_num("CHESS_TOKEN_TTL", 30 * 86400)  # s : durée de vie d'un jeton
ALLOW_LEGACY    = _env_flag("CHESS_ALLOW_LEGACY", True)  # accepte l'ancien protocole (join sans "lobby")
STRICT_NAMES    = _env_flag("CHESS_STRICT_NAMES", False)  # pseudo déjà classé : jeton obligatoire
RATE_BURST      = _env_num("CHESS_RATE_BURST", 60)       # messages acceptés d'un coup
RATE_PER_SEC    = _env_num("CHESS_RATE_PER_SEC", 30)     # débit moyen toléré (messages / s)
RATE_KICK       = _env_num("CHESS_RATE_KICK", 200, int)  # messages rejetés avant déconnexion
MAX_CONN_PER_IP = _env_num("CHESS_MAX_CONN_PER_IP", 50, int)
LOST_TTL        = 3600   # on garde si longtemps le résultat d'une partie perdue pendant une absence


def clean_name(raw, default="Joueur"):
    name = "".join(ch for ch in str(raw or "") if ch.isprintable()).strip()[:24]
    return name or default


def other(color):
    return "black" if color == "white" else "white"


# ══════════════════════════════════════════════════════════════════════════
#  Client connecté
# ══════════════════════════════════════════════════════════════════════════
class Client:
    def __init__(self, conn, addr, clock=time.time):
        self.conn = conn
        self.addr = addr
        self.name = "Joueur"
        self.key = None             # identité (pseudo en minuscules), fixée au join
        self.alive = True
        self.lobby = False          # True = nouveau protocole (salon)
        self.resumable = False      # le client sait reprendre une partie (délai de grâce)
        self.room = None            # Room en cours (en attente / en jeu / terminée)
        self.color = None
        self.tournament = None      # Tournament auquel le joueur participe
        self.last_seen = clock()
        self._out = queue.Queue()
        self._buf = b""
        self._closed = False
        self._tokens = RATE_BURST   # seau à jetons (limitation de débit)
        self._rate_ts = clock()
        self.rejected = 0

    # -- limitation de débit : seau à jetons (RATE_BURST messages, RATE_PER_SEC par seconde)
    def allow(self, now):
        self._tokens = min(RATE_BURST, self._tokens + (now - self._rate_ts) * RATE_PER_SEC)
        self._rate_ts = now
        if self._tokens >= 1:
            self._tokens -= 1
            return True
        return False

    # -- envoi : file d'attente + thread d'écriture (un client lent ne bloque personne)
    def send(self, msg):
        if self.alive:
            self._out.put((json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode())

    def _writer(self):
        while True:
            data = self._out.get()
            if data is None:
                self._shutdown()
                return
            try:
                self.conn.sendall(data)
            except OSError:
                logger.debug("écriture impossible vers %s : connexion fermée", self.name)
                self.close()
                return

    def _shutdown(self):
        # OSError attendue et sans importance : la connexion est souvent déjà fermée par l'autre bout
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            logger.debug("shutdown de %s : déjà fermée", self.name)
        try:
            self.conn.close()
        except OSError:
            logger.debug("close de %s : déjà fermée", self.name)

    def close(self, flush=False):
        """flush=True : le thread d'écriture vide d'abord la file (ex. message d'erreur) puis ferme."""
        if self._closed:
            return
        self._closed = True
        self.alive = False
        self._out.put(None)
        if not flush:
            self._shutdown()

    def recv_line(self):
        while b"\n" not in self._buf:
            if len(self._buf) > MAX_LINE:
                logger.warning("message trop long de %s (%s) : déconnexion", self.name, self.addr[0])
                return None
            try:
                chunk = self.conn.recv(4096)
            except OSError:
                return None
            if not chunk:
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        if len(line) > MAX_LINE:
            logger.warning("message trop long de %s (%s) : déconnexion", self.name, self.addr[0])
            return None
        return line.decode(errors="replace").strip()


# ══════════════════════════════════════════════════════════════════════════
#  Salle = une partie entre deux joueurs
# ══════════════════════════════════════════════════════════════════════════
class Room:
    def __init__(self, hub, code=None, public=False, host=None, host_color="random",
                 match=None, legacy=False):
        self.hub = hub
        self.code = code
        self.public = public
        self.host = host
        self.host_color = host_color
        self.match = match            # Match de tournoi (ou None)
        self.legacy = legacy
        self.players = []
        self.state = "waiting"        # waiting | playing | over
        self.white = self.black = None
        self.moves = 0                # coups joués (promotions exclues) -> à qui le tour
        self.last_move = hub.clock()
        self.reports = {}
        self.report_deadline = None
        self.result = None
        self.reason = None
        self.label = ""
        self.pos = None               # Position (rules.py) : le serveur suit la partie
        self.held = []                # coups de l'adversaire reçus pendant une promotion en attente
        self.illegal = {}             # client -> nombre de coups refusés
        self.history = []             # coups validés (même format que les messages « move »), pour resync
        self.suspended = {}           # client déconnecté -> fin de son délai de grâce

    # -- joueurs
    def add(self, client):
        self.players.append(client)
        client.room = self

    def detach(self, client):
        if client in self.players:
            self.players.remove(client)
        if client.room is self:
            client.room = None
        if not self.players and self.code:
            self.hub.rooms.pop(self.code, None)

    def opponent_of(self, client):
        return next((p for p in self.players if p is not client), None)

    # -- démarrage
    def start(self, white, black, label=""):
        self.state = "playing"
        self.white, self.black = white, black
        self.label = label
        white.color, black.color = "white", "black"
        self.pos = Position()
        self.held, self.illegal, self.history = [], {}, []
        self.last_move = self.hub.clock()
        for me, opp in ((white, black), (black, white)):
            me.send({"type": "welcome", "color": me.color, "opponent": opp.name, "label": label,
                     "elo": self.hub.elo_of(me), "opponent_elo": self.hub.elo_of(opp)})
        white.send({"type": "start"})
        black.send({"type": "start"})
        logger.info("[Partie] %s (blanc) vs %s (noir)%s", white.name, black.name,
                    f" — {label}" if label else "")

    def start_pair(self):
        a, b = self.players[0], self.players[1]
        if self.host_color == "white":
            white, black = a, b
        elif self.host_color == "black":
            white, black = b, a
        else:
            white, black = (a, b) if random.random() < 0.5 else (b, a)
        self.start(white, black)

    # -- fin de partie
    def finish(self, result, reason):
        """result : 'white' | 'black' | 'draw'. Appelé une seule fois."""
        if self.state == "over":
            return
        self.state = "over"
        self.result, self.reason = result, reason
        logger.info("[Partie] terminée : %s (%s)", result, reason)
        self.hub.on_room_finished(self, result, reason)
        if self.match is not None:
            self.match.tournament.on_room_result(self.match, result, reason)

    def player_left(self, client, reason="disconnect"):
        if self.state == "playing":
            if self.reports:
                # la partie était déjà finie (mat / pat) : on garde le résultat annoncé,
                # le joueur qui ferme tout de suite ne perd pas par forfait
                self.finish(next(iter(self.reports.values())), "mat/nul")
            else:
                opp = self.black if client is self.white else self.white
                if opp is not None and opp.alive and opp.room is self:
                    opp.send({"type": "resign", "color": client.color, "reason": reason})
                self.finish(other(client.color), reason)
        self.suspended.pop(client, None)
        self.detach(client)

    # -- reconnexion : le joueur reste dans la salle (connexion morte) pendant le délai de grâce
    def suspend(self, client, until):
        self.suspended[client] = until
        opp = self.opponent_of(client)
        if opp is not None and opp.alive:
            opp.send({"type": "opponent_disconnected", "name": client.name,
                      "grace": max(0, int(until - self.hub.clock()))})

    def reattach(self, old, new):
        """Le joueur `old` (connexion perdue) revient avec la connexion `new`."""
        self.players = [new if p is old else p for p in self.players]
        if self.white is old:
            self.white = new
        if self.black is old:
            self.black = new
        if self.host is old:
            self.host = new
        new.color, new.room = old.color, self
        old.room = None
        if old in self.illegal:
            self.illegal[new] = self.illegal.pop(old)
        self.held = [(new if s is old else s, d) for s, d in self.held]
        self.suspended.pop(old, None)
        opp = self.opponent_of(new)
        if opp is not None and opp.alive:
            opp.send({"type": "opponent_reconnected", "name": new.name})

    def resync_msg(self, client):
        """Position complète pour resynchroniser un client qui revient."""
        pos = self.pos
        opp = self.opponent_of(client)
        return {
            "type": "resync", "color": client.color, "opponent": opp.name if opp else "Adversaire",
            "label": self.label, "turn": pos.turn, "moves": list(self.history),
            "board": [[list(p) if p else None for p in row] for row in pos.board],
            "promo": list(pos.promo) if pos.promo else None,
            "elo": self.hub.elo_of(client), "opponent_elo": self.hub.elo_of(opp) if opp else None,
        }

    # -- messages
    def handle(self, sender, msg):
        t = msg.get("type")
        opp = next((p for p in self.players if p is not sender), None)

        if t == "chat":
            if opp and opp.alive and self.state != "waiting":
                opp.send({"type": "chat", "name": sender.name,
                          "text": str(msg.get("text", ""))[:200]})
            return
        if t == "sync":
            if self.state == "playing" and self.pos is not None:
                sender.send(self.resync_msg(sender))
            return
        if self.state != "playing":
            return
        if t == "move":
            data = msg.get("data")
            if not isinstance(data, dict):
                return
            if data.get("type") == "promotion":
                self._on_promotion(sender, opp, data)
            elif self.pos.promo is not None:
                if sender.color == self.pos.promo[2]:
                    self._reject(sender, opp, "Choisissez d'abord la pièce de promotion.")
                else:
                    self.held.append((sender, data))      # rejoué dès que la promotion arrive
            else:
                self._on_move(sender, opp, data)
        elif t == "resign":
            if opp and opp.alive:
                opp.send({"type": "resign", "color": sender.color, "reason": "resign"})
            self.finish(other(sender.color), "resign")
        elif t == "game_over":
            res = msg.get("result")
            if res not in ("white", "black", "draw"):
                return
            self.reports[sender.color] = res
            if len(self.reports) == 2:
                a, b = self.reports["white"], self.reports["black"]
                self.finish(a if a == b else "draw", "mat/nul" if a == b else "conflit")
            elif self.report_deadline is None:
                self.report_deadline = self.hub.clock() + REPORT_GRACE

    # -- validation des coups (le serveur fait foi) -------------------------
    @staticmethod
    def _ints(data, *keys):
        vals = [data.get(k) for k in keys]
        if all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 8 for v in vals):
            return vals
        return None

    def _reject(self, sender, opp, why):
        """Refuse un coup : il n'est pas transmis. Après MAX_ILLEGAL refus, le joueur perd."""
        n = self.illegal[sender] = self.illegal.get(sender, 0) + 1
        logger.info("[Partie] coup refusé (%s) : %s [%d/%d]", sender.name, why, n, MAX_ILLEGAL)
        sender.send({"type": "error", "msg": why})
        if n >= MAX_ILLEGAL and self.state == "playing":
            if opp and opp.alive:
                opp.send({"type": "resign", "color": sender.color, "reason": "resign"})
            sender.send({"type": "resign", "color": sender.color, "reason": "resign"})
            self.finish(other(sender.color), "coups illégaux")

    def _on_move(self, sender, opp, data):
        pos = self.pos
        if sender.color != pos.turn:
            return self._reject(sender, opp, "Ce n'est pas votre tour.")
        v = self._ints(data, "from_row", "from_col", "to_row", "to_col")
        if v is None or not pos.is_legal(*v):
            return self._reject(sender, opp, "Coup illégal refusé par le serveur.")
        needs_promo = pos.push(*v)
        self.moves += 1
        self.last_move = self.hub.clock()
        out = {"from_row": v[0], "from_col": v[1], "to_row": v[2], "to_col": v[3]}
        self.history.append(out)
        if opp and opp.alive:
            opp.send({"type": "move", "data": out})
        if not needs_promo:      # sinon on attend le choix de la pièce avant d'évaluer mat / pat
            self._check_end(sender)

    def _on_promotion(self, sender, opp, data):
        pos = self.pos
        v = self._ints(data, "row", "col")
        ptype = data.get("piece_type")
        if (pos.promo is None or sender.color != pos.promo[2] or v is None
                or ptype not in PROMOTION_TYPES or not pos.promote(v[0], v[1], ptype)):
            return self._reject(sender, opp, "Promotion refusée par le serveur.")
        self.last_move = self.hub.clock()
        out = {"type": "promotion", "row": v[0], "col": v[1], "piece_type": ptype}
        self.history.append(out)
        if opp and opp.alive:
            opp.send({"type": "move", "data": out})
        self._check_end(sender)
        held, self.held = self.held, []      # coups de l'adversaire arrivés entre-temps
        for h_sender, h_data in held:
            if self.state != "playing":
                break
            self._on_move(h_sender, sender, h_data)

    def _check_end(self, mover):
        """Mat / pat / deux rois seuls : le serveur tranche sans attendre les clients."""
        st = self.pos.status()
        if st == "checkmate":
            self.finish(mover.color, "mat")
        elif st in ("stalemate", "kings_draw"):
            self.finish("draw", st)

    # -- surveillance (appelée chaque seconde)
    def tick(self, now):
        if self.state != "playing":
            return
        if self.report_deadline and now > self.report_deadline and self.reports:
            self.finish(next(iter(self.reports.values())), "mat/nul")
            return
        if self.match is not None and now - self.last_move > MOVE_TIMEOUT:
            loser = "white" if self.moves % 2 == 0 else "black"
            for p in self.players:
                p.send({"type": "resign", "color": loser, "reason": "timeout"})
            self.finish(other(loser), "timeout")


# ══════════════════════════════════════════════════════════════════════════
#  Tournoi à élimination directe
# ══════════════════════════════════════════════════════════════════════════
class TPlayer:
    def __init__(self, client, name, key=None):
        self.client = client
        self.name = name
        self.key = key if key is not None else (client.key if client is not None else None)
        self.connected = client is not None
        self.out = False
        self.grace_until = None     # absent mais autorisé à revenir jusqu'à cette date

    def present(self, now):
        return self.connected or (self.grace_until is not None and now < self.grace_until)


class Match:
    def __init__(self, tournament, rnd, idx):
        self.tournament = tournament
        self.rnd, self.idx = rnd, idx
        self.a = self.b = None
        self.bye = False
        self.state = "waiting"      # waiting | pending | playing | done
        self.winner = None
        self.reason = None
        self.ready = set()
        self.deadline = None
        self.room = None
        self.draws = 0              # parties nulles déjà jouées (les couleurs alternent)

    def white(self):
        return self.a if self.draws % 2 == 0 else self.b

    def black(self):
        return self.b if self.draws % 2 == 0 else self.a

    def players(self):
        return [p for p in (self.a, self.b) if p is not None]


class Tournament:
    def __init__(self, hub, code, name, host, max_players, public):
        self.hub = hub
        self.code = code
        self.name = name
        self.max = max_players
        self.public = public
        self.status = "lobby"       # lobby | running | finished
        self.players = []
        self.host = None
        self.rounds = []
        self.champion = None
        if host is not None:        # host=None : tournoi restauré depuis la base (from_dict)
            self.add_player(host)
            self.host = self.players[0]

    # -- persistance
    def to_dict(self):
        idx = {id(p): i for i, p in enumerate(self.players)}

        def ref(p):
            return idx.get(id(p)) if p is not None else None
        return {
            "code": self.code, "name": self.name, "max": self.max, "public": self.public,
            "status": self.status, "host": ref(self.host), "champion": ref(self.champion),
            "players": [{"name": p.name, "key": p.key, "out": p.out} for p in self.players],
            "rounds": [[{"a": ref(m.a), "b": ref(m.b), "bye": m.bye, "state": m.state,
                         "winner": ref(m.winner), "reason": m.reason, "draws": m.draws}
                        for m in rnd] for rnd in self.rounds],
        }

    @classmethod
    def from_dict(cls, hub, d, now):
        """Recrée un tournoi sans aucun client connecté : les inscrits ont RESTORE_GRACE pour revenir
        (avec leur jeton). Une partie qui se jouait est à rejouer (la position n'est pas sauvegardée)."""
        t = cls(hub, d["code"], d["name"], None, int(d["max"]), bool(d["public"]))
        t.status = d["status"]
        for pd in d["players"]:
            p = TPlayer(None, pd["name"], pd["key"])
            p.out = bool(pd["out"])
            p.grace_until = None if p.out else now + RESTORE_GRACE
            t.players.append(p)

        def pl(i):
            return t.players[i] if i is not None else None
        t.host = pl(d["host"])
        t.champion = pl(d["champion"])
        for r, rnd in enumerate(d["rounds"]):
            row = []
            for i, md in enumerate(rnd):
                m = Match(t, r, i)
                m.a, m.b, m.winner = pl(md["a"]), pl(md["b"]), pl(md["winner"])
                m.bye, m.reason, m.draws = bool(md["bye"]), md["reason"], int(md["draws"])
                m.state = md["state"]
                if m.state in ("pending", "playing"):
                    m.state = "pending"
                    m.deadline = now + RESTORE_GRACE + READY_TIMEOUT
                row.append(m)
            t.rounds.append(row)
        return t

    # -- inscription
    def entry(self, client):
        return next((p for p in self.players if p.client is client), None)

    def entry_by_key(self, key):
        return next((p for p in self.players if p.key is not None and p.key == key), None)

    def add_player(self, client):
        base, name, n = client.name, client.name, 2
        while any(p.name == name for p in self.players):
            name = f"{base[:20]} ({n})"
            n += 1
        p = TPlayer(client, name)
        self.players.append(p)
        client.tournament = self
        return p

    def reattach(self, p, client):
        """Un inscrit revient (jeton valide) avec une nouvelle connexion."""
        p.client, p.connected, p.grace_until = client, True, None
        client.tournament = self
        self.broadcast()

    # -- lancement : tableau à élimination directe, byes répartis
    def start(self):
        n = len(self.players)
        size = 4
        while size < n:
            size *= 2
        n_matches = size // 2
        n_rounds = size.bit_length() - 1
        byes = size - n
        bits = max(1, (n_matches - 1).bit_length())
        order = sorted(range(n_matches), key=lambda i: int(format(i, f"0{bits}b")[::-1], 2))
        bye_slots = set(order[:byes])

        pool = self.players[:]
        random.shuffle(pool)
        self.rounds = [[Match(self, r, i) for i in range(size >> (r + 1))] for r in range(n_rounds)]
        for i, m in enumerate(self.rounds[0]):
            m.a = pool.pop()
            if i in bye_slots:
                m.bye = True
            else:
                m.b = pool.pop()
        self.status = "running"
        logger.info("[Tournoi %s] lancé : %d joueurs, %d tours", self.code, n, n_rounds)
        self._after()

    # -- progression
    def _round_label(self, rnd):
        left = len(self.rounds) - 1 - rnd
        return {0: "FINALE", 1: "DEMI-FINALE", 2: "QUART DE FINALE",
                3: "HUITIÈME DE FINALE"}.get(left, f"TOUR {rnd + 1}")

    def _finish_match(self, m, winner, reason):
        m.winner, m.reason, m.state = winner, reason, "done"
        m.room = None
        if not m.bye:
            for p in m.players():
                if p is not winner:
                    p.out = True
        if m.rnd + 1 < len(self.rounds):
            nxt = self.rounds[m.rnd + 1][m.idx // 2]
            if m.idx % 2 == 0:
                nxt.a = winner
            else:
                nxt.b = winner
        else:
            self.champion = winner
            self.status = "finished"
            logger.info("[Tournoi %s] champion : %s", self.code, winner.name)

    def _advance(self):
        now = self.hub.clock()
        changed = True
        while changed:
            changed = False
            for rnd in self.rounds:
                for m in rnd:
                    if m.state != "waiting" or m.a is None:
                        continue
                    if m.bye:
                        self._finish_match(m, m.a, "bye")
                        changed = True
                    elif m.b is not None:
                        if m.a.present(now) and m.b.present(now):
                            m.state = "pending"
                            m.ready.clear()
                            m.deadline = now + READY_TIMEOUT
                        else:
                            winner = m.b if not m.a.present(now) and m.b.present(now) else m.a
                            self._finish_match(m, winner, "forfait")
                            changed = True

    def _after(self):
        self._advance()
        self.broadcast()
        now = self.hub.clock()
        if not any(p.present(now) for p in self.players):
            self.hub.drop_tournament(self.code)

    def match_of(self, p, states=("pending", "playing")):
        for rnd in self.rounds:
            for m in rnd:
                if m.state in states and p in (m.a, m.b):
                    return m
        return None

    def ready(self, client):
        p = self.entry(client)
        if p is None or self.status != "running":
            return
        if client.room is not None and client.room.state == "over":
            client.room.detach(client)
        m = self.match_of(p, ("pending",))
        if m is None:
            self.send_state(client)
            return
        m.ready.add(p)
        if len(m.ready) == 2:
            w, b = m.white(), m.black()
            room = Room(self.hub, match=m)
            room.add(w.client)
            room.add(b.client)
            m.room, m.state = room, "playing"
            room.start(w.client, b.client,
                       label=f"TOURNOI · {self._round_label(m.rnd)}")
        self.broadcast()

    def on_room_result(self, m, result, reason):
        if result == "draw":
            m.draws += 1
            if m.draws >= 3:
                self._finish_match(m, random.choice(m.players()), "tirage au sort")
            else:
                m.state, m.room = "pending", None
                m.ready.clear()
                m.deadline = self.hub.clock() + READY_TIMEOUT
        else:
            winner = m.white() if result == "white" else m.black()
            self._finish_match(m, winner, reason)
        self._after()

    def tick(self, now):
        if self.status != "running":
            return
        for rnd in self.rounds:
            for m in rnd:
                if m.state == "pending" and m.deadline and now > m.deadline:
                    ready = [p for p in m.players() if p in m.ready]
                    winner = ready[0] if len(ready) == 1 else random.choice(m.players())
                    self._finish_match(m, winner, "forfait" if len(ready) == 1 else "tirage au sort")
                    self._after()
                    return

    # -- départ d'un joueur (déconnexion, fin du délai de grâce ou t_leave)
    def player_gone(self, client, reason="leave", p=None):
        if p is None:
            p = self.entry(client)
        if p is None:
            return
        if client is None:
            client = p.client
        if client is not None:
            client.tournament = None
        p.connected = False
        p.grace_until = None
        if self.status == "lobby":
            if p in self.players:
                self.players.remove(p)
            if p is self.host:
                for q in self.players:
                    if q.client:
                        q.client.tournament = None
                        q.client.send({"type": "tournament_closed",
                                       "reason": "L'hôte a quitté le tournoi."})
                self.players.clear()
                self.hub.drop_tournament(self.code)
                return
            self.broadcast()
            return
        room = client.room if client is not None else None
        if room is not None and room.state == "playing":
            room.player_left(client, reason)
        elif room is not None:
            room.detach(client)
        p.client = None
        for m in [m for rnd in self.rounds for m in rnd if m.state == "pending" and p in (m.a, m.b)]:
            self._finish_match(m, m.b if p is m.a else m.a, "forfait")
        self._after()

    # -- état envoyé aux clients
    def snapshot(self, p):
        def nm(x):
            return x.name if x else None
        me = {"name": p.name, "host": p is self.host, "out": p.out,
              "champion": self.champion is p, "match": None}
        m = self.match_of(p) if self.status == "running" else None
        if m is not None:
            opp = m.b if p is m.a else m.a
            me["match"] = {"opponent": opp.name, "state": m.state, "ready": p in m.ready,
                           "label": self._round_label(m.rnd),
                           "secs": max(0, int((m.deadline or 0) - self.hub.clock())) if m.state == "pending" else 0}
        return {
            "type": "tournament", "code": self.code, "name": self.name, "status": self.status,
            "max": self.max, "public": self.public, "host": self.host.name if self.host else "",
            "players": [{"name": q.name, "out": q.out, "online": q.connected} for q in self.players],
            "rounds": [[{"a": nm(x.a), "b": nm(x.b), "winner": nm(x.winner), "state": x.state,
                         "reason": x.reason, "bye": x.bye} for x in rnd] for rnd in self.rounds],
            "labels": [self._round_label(r) for r in range(len(self.rounds))],
            "champion": nm(self.champion), "me": me,
        }

    def send_state(self, client):
        p = self.entry(client)
        if p is not None:
            client.send(self.snapshot(p))

    def broadcast(self):
        self.hub.persist_tournament(self)
        for p in self.players:
            if p.connected and p.client is not None:
                p.client.send(self.snapshot(p))


# ══════════════════════════════════════════════════════════════════════════
#  Hub : tout l'état du serveur, protégé par un seul verrou
# ══════════════════════════════════════════════════════════════════════════
class Hub:
    def __init__(self, store=None, clock=time.time, grace=None, secret=None):
        self.lock = threading.RLock()
        self.clock = clock
        self._grace = grace
        self.store = store if store is not None else Store(os.environ.get("CHESS_DB", DEFAULT_DB))
        sec = secret or os.environ.get("CHESS_SECRET") or self._stored_secret()
        self.signer = TokenSigner(sec, clock=clock, ttl=TOKEN_TTL)
        self.clients = set()
        self.by_key = {}            # identité -> Client actif
        self.rooms = {}             # code -> Room (parties à 2 créées à la main)
        self.tournaments = {}       # code -> Tournament
        self.quick = []             # joueurs en attente d'une partie rapide
        self.legacy_waiting = None  # joueur en attente (ancien protocole)
        self.grace = {}             # identité -> {"client","room","tournament","until"} (absents autorisés à revenir)
        self.lost = {}              # identité -> (date, message) : résultat d'une partie perdue pendant l'absence
        self._ip_count = {}
        self._restore_tournaments()

    @property
    def grace_secs(self):
        return RECONNECT_GRACE if self._grace is None else self._grace

    def _stored_secret(self):
        try:
            return self.store.get_or_create_secret()
        except sqlite3.Error:
            logger.exception("secret non persisté : jetons invalides après un redémarrage")
            import secrets
            return secrets.token_hex(32)

    # -- base de données (les erreurs sont journalisées, jamais fatales)
    def persist_tournament(self, t):
        try:
            self.store.save_tournament(t.code, t.to_dict())
        except (sqlite3.Error, TypeError, ValueError):
            logger.exception("sauvegarde du tournoi %s impossible", t.code)

    def drop_tournament(self, code):
        self.tournaments.pop(code, None)
        try:
            self.store.delete_tournament(code)
        except sqlite3.Error:
            logger.exception("suppression du tournoi %s impossible", code)

    def _restore_tournaments(self):
        try:
            rows = self.store.load_tournaments()
        except sqlite3.Error:
            logger.exception("lecture des tournois impossible")
            return
        now = self.clock()
        for d in rows:
            try:
                if d.get("status") == "finished":
                    self.store.delete_tournament(d["code"])
                    continue
                t = Tournament.from_dict(self, d, now)
                t._advance()
            except (KeyError, IndexError, TypeError, ValueError, sqlite3.Error):
                logger.exception("tournoi illisible en base : ignoré (%r)", d.get("code") if isinstance(d, dict) else d)
                continue
            self.tournaments[t.code] = t
            for p in t.players:
                if not p.out and p.key:
                    self.grace[p.key] = {"client": None, "room": None, "tournament": t,
                                         "until": p.grace_until}
            logger.info("[Tournoi %s] restauré (%d inscrits, %s)", t.code, len(t.players), t.status)

    def elo_of(self, c):
        if c is None or not c.key:
            return None
        try:
            return self.store.get_elo(c.key)
        except sqlite3.Error:
            logger.exception("lecture de l'Elo impossible")
            return ELO_START

    def on_room_finished(self, room, result, reason):
        """Partie terminée : mise à jour Elo des deux joueurs (parties du salon seulement)."""
        w, b = room.white, room.black
        if room.legacy or w is None or b is None or not w.key or not b.key or w.key == b.key:
            return
        if room.moves < 2:          # partie abandonnée avant que chacun ait joué : non classée
            return
        try:
            res = self.store.record_game((w.key, w.name), (b.key, b.name), result, reason)
        except sqlite3.Error:
            logger.exception("enregistrement de la partie impossible")
            return
        for c, side, opp in ((w, "white", b), (b, "black", w)):
            r = res[side]
            outcome = "draw" if result == "draw" else ("win" if result == side else "loss")
            c.send({"type": "rating", "elo": r["elo"], "before": r["before"], "delta": r["delta"],
                    "result": outcome, "opponent": opp.name, "opponent_elo": res[other(side)]["elo"]})

    def new_code(self):
        while True:
            code = "".join(random.choice(CODE_ALPHABET) for _ in range(4))
            if code not in self.rooms and code not in self.tournaments:
                return code

    # -- limitation des connexions par adresse IP
    def ip_acquire(self, ip):
        with self.lock:
            n = self._ip_count.get(ip, 0)
            if n >= MAX_CONN_PER_IP:
                logger.warning("trop de connexions depuis %s : refusée", ip)
                return False
            self._ip_count[ip] = n + 1
            return True

    def ip_release(self, ip):
        with self.lock:
            n = self._ip_count.get(ip, 0) - 1
            if n > 0:
                self._ip_count[ip] = n
            else:
                self._ip_count.pop(ip, None)

    # -- cycle de vie des clients
    def _reject_join(self, c, code, msg):
        c.send({"type": "error", "code": code, "msg": msg})
        logger.info("[Serveur] connexion refusée (%s) : %s", c.addr[0] if c.addr else "?", code)
        return False

    def _name_in_use(self, key, now):
        holder = self.by_key.get(key)
        if holder is not None and holder.alive:
            return True
        if key in self.grace:
            return True
        for t in self.tournaments.values():
            p = t.entry_by_key(key)
            if p is not None and p.present(now):
                return True
        return False

    def client_joined(self, c, msg):
        """Identifie le client. Retourne True s'il est accepté ; sinon un message d'erreur
        (avec un « code ») a été mis en file : l'appelant ferme la connexion."""
        with self.lock:
            now = self.clock()
            name = clean_name(msg.get("name"))
            key = name.casefold()
            c.lobby = bool(msg.get("lobby"))
            c.resumable = bool(msg.get("resume")) and c.lobby
            if not c.lobby and not ALLOW_LEGACY:
                return self._reject_join(c, "legacy_refused", "Ancien protocole désactivé : mettez le jeu à jour.")
            owner = None
            token = msg.get("token")
            if token not in (None, ""):
                owner = self.signer.verify(token)
                if owner != key:
                    return self._reject_join(c, "invalid_token", "Jeton de session invalide ou expiré.")
            if owner != key:
                if self._name_in_use(key, now):
                    return self._reject_join(c, "name_taken", f"Le pseudo « {name} » est déjà utilisé.")
                if STRICT_NAMES:
                    p = self._player(key)
                    if p and p["games"] > 0:
                        return self._reject_join(c, "name_registered",
                                                 f"Le pseudo « {name} » est protégé : jeton requis.")
            # reprise : l'ancienne connexion du même joueur (peut-être déjà morte sans que le serveur le sache)
            old = self.by_key.get(key)
            if old is not None and old is not c and old in self.clients:
                old.send({"type": "error", "code": "replaced",
                          "msg": "Session reprise depuis une autre connexion."})
                self._drop_client(old, force_grace=True)
                old.close(flush=True)
            entry = self.grace.pop(key, None) if owner == key else None
            c.name, c.key = name, key
            c.last_seen = now
            self.clients.add(c)
            self.by_key[key] = c
            player = self._touch(key, name)
            if c.lobby:
                c.send({"type": "lobby", "name": name, "online": len(self.clients),
                        "token": self.signer.issue(key), "resumed": entry is not None,
                        "grace": self.grace_secs, "elo": player["elo"] if player else ELO_START})
            else:
                self._legacy_join(c)
            if owner == key:
                lost = self.lost.pop(key, None)
                if lost is not None:
                    c.send(lost[1])
                if entry is not None:
                    self._resume_room(c, entry)
                self._reattach_tournament(c)
            return True

    def _player(self, key):
        try:
            return self.store.get_player(key)
        except sqlite3.Error:
            logger.exception("lecture du joueur impossible")
            return None

    def _touch(self, key, name):
        try:
            return self.store.touch_player(key, name)
        except sqlite3.Error:
            logger.exception("enregistrement du joueur impossible")
            return None

    def _resume_room(self, c, entry):
        old, room = entry.get("client"), entry.get("room")
        if room is None or old is None:
            return
        if room.state == "playing" and old in room.players:
            room.reattach(old, c)
            c.send(room.resync_msg(c))
            logger.info("[Partie] %s est revenu dans sa partie", c.name)
        else:       # la partie s'est terminée pendant l'absence
            c.send({"type": "game_result", "result": room.result, "reason": room.reason})
            room.detach(old)

    def _reattach_tournament(self, c):
        for t in list(self.tournaments.values()):
            p = t.entry_by_key(c.key)
            if p is not None and (p.client is None or p.client is not c):
                t.reattach(p, c)
                logger.info("[Tournoi %s] %s est revenu", t.code, c.name)
                return

    def client_left(self, c):
        with self.lock:
            if c not in self.clients:
                return
            self._drop_client(c)

    def _drop_client(self, c, force_grace=False):
        """Retire un client. Si une partie ou un tournoi est en cours et que le joueur peut reprendre
        (client compatible ou reprise par jeton), il garde sa place pendant le délai de grâce."""
        self.clients.discard(c)
        c.alive = False
        if self.by_key.get(c.key) is c:
            del self.by_key[c.key]
        if c in self.quick:
            self.quick.remove(c)
        if self.legacy_waiting is c:
            self.legacy_waiting = None
        t, room = c.tournament, c.room
        secs = self.grace_secs if (c.resumable or force_grace) and c.key and c.lobby else 0
        if secs > 0:
            p = t.entry(c) if t is not None else None
            in_game = room is not None and room.state == "playing" and not room.reports
            in_t = p is not None and t.status == "running" and not p.out
            if in_game or in_t:
                until = self.clock() + secs
                self.grace[c.key] = {"client": c, "room": room if in_game else None,
                                     "tournament": t if in_t else None, "until": until}
                if in_game:
                    room.suspend(c, until)
                if in_t:
                    p.connected, p.grace_until = False, until
                    t.broadcast()
                logger.info("[Serveur] %s déconnecté : %ds pour revenir", c.name, secs)
                return
        if t:
            t.player_gone(c, "disconnect")
        if c.room:
            c.room.player_left(c)

    def _expire(self, key, e):
        """Le délai de grâce est écoulé : forfait."""
        self.grace.pop(key, None)
        old, room, t = e.get("client"), e.get("room"), e.get("tournament")
        logger.info("[Serveur] délai de reconnexion écoulé pour %s", key)
        if room is not None and old is not None and room.state == "playing" and old in room.players:
            self.lost[key] = (self.clock(), {"type": "game_result", "result": other(old.color),
                                             "reason": "disconnect"})
        if t is not None:
            t.player_gone(old, "disconnect", p=t.entry_by_key(key))
        elif room is not None and old is not None:
            room.player_left(old, "disconnect")

    def _legacy_join(self, c):
        w = self.legacy_waiting
        if w is not None and w.alive and w is not c:
            self.legacy_waiting = None
            room = Room(self, legacy=True)
            room.add(w)
            room.add(c)
            room.start(w, c)
        else:
            self.legacy_waiting = c
            room = Room(self, legacy=True)
            room.add(c)
            c.send({"type": "waiting"})

    # -- aiguillage des messages
    def handle(self, c, msg):
        t = msg.get("type")
        if not isinstance(t, str):
            return
        now = self.clock()
        c.last_seen = now
        if t == "pong":
            return
        if not c.allow(now):                   # limitation de débit
            c.rejected += 1
            if c.rejected == 1 or c.rejected % 20 == 0:
                c.send({"type": "error", "code": "rate_limited", "msg": "Trop de messages, ralentissez."})
            if c.rejected >= RATE_KICK:
                logger.warning("[Serveur] %s : flot de messages, déconnecté", c.name)
                c.close(flush=True)
            return
        with self.lock:
            if c not in self.clients:
                return
            if t in ("move", "chat", "resign", "game_over", "sync"):
                if c.room is not None:
                    c.room.handle(c, msg)
                return
            if not c.lobby:
                return
            fn = {
                "list": self._on_list, "quick": self._on_quick, "cancel": self._on_cancel,
                "create_room": self._on_create_room, "join_room": self._on_join_room,
                "leave_room": self._on_leave_room, "leaderboard": self._on_leaderboard,
                "t_create": self._on_t_create, "t_join": self._on_t_join,
                "t_start": self._on_t_start, "t_get": self._on_t_get,
                "t_ready": self._on_t_ready, "t_leave": self._on_t_leave,
            }.get(t)
            if fn:
                fn(c, msg)

    def _free(self, c):
        """Le joueur peut-il commencer quelque chose de nouveau ?"""
        if c.room is not None and c.room.state == "over":
            c.room.detach(c)
        if c.tournament is not None or c.room is not None or c in self.quick:
            c.send({"type": "error", "msg": "Vous êtes déjà dans une partie ou un tournoi."})
            return False
        return True

    # -- classement
    def _on_leaderboard(self, c, msg):
        try:
            n = int(msg.get("n", 10))
        except (TypeError, ValueError):
            n = 10
        try:
            top = self.store.leaderboard(n)
            rank = self.store.rank_of(c.key)
        except sqlite3.Error:
            logger.exception("lecture du classement impossible")
            c.send({"type": "error", "msg": "Classement indisponible."})
            return
        for i, row in enumerate(top, 1):
            row["rank"] = i
        c.send({"type": "leaderboard", "top": top,
                "me": {"name": c.name, "elo": self.elo_of(c), "rank": rank}})

    # -- liste
    def _on_list(self, c, msg):
        rooms = [{"code": r.code, "host": r.host.name} for r in self.rooms.values()
                 if r.public and r.state == "waiting" and r.host is not None and r.host.alive]
        tours = [{"code": t.code, "name": t.name, "host": t.host.name,
                  "n": len(t.players), "max": t.max}
                 for t in self.tournaments.values() if t.public and t.status == "lobby"]
        c.send({"type": "rooms", "rooms": rooms[:40], "tournaments": tours[:40]})

    # -- partie rapide / parties à 2
    def _on_quick(self, c, msg):
        if not self._free(c):
            return
        self.quick = [q for q in self.quick if q.alive]
        if self.quick:
            other_c = self.quick.pop(0)
            room = other_c.room
            room.add(c)
            room.start_pair()
        else:
            room = Room(self, host=c)
            room.add(c)
            self.quick.append(c)
            c.send({"type": "waiting"})

    def _on_cancel(self, c, msg):
        if c in self.quick:
            self.quick.remove(c)
        if c.room is not None and c.room.state == "waiting":
            c.room.detach(c)
        c.send({"type": "cancelled"})

    def _on_create_room(self, c, msg):
        if not self._free(c):
            return
        if len(self.rooms) >= MAX_ROOMS:
            c.send({"type": "error", "msg": "Serveur plein, réessayez plus tard."})
            return
        color = msg.get("color") if msg.get("color") in ("white", "black") else "random"
        room = Room(self, code=self.new_code(), public=bool(msg.get("public", True)),
                    host=c, host_color=color)
        self.rooms[room.code] = room
        room.add(c)
        c.send({"type": "room_created", "code": room.code, "public": room.public})
        c.send({"type": "waiting"})

    def _on_join_room(self, c, msg):
        if not self._free(c):
            return
        code = str(msg.get("code", "")).strip().upper()
        room = self.rooms.get(code)
        if room is None or room.state != "waiting" or room.host is None or not room.host.alive:
            c.send({"type": "error", "msg": f"Aucune partie en attente avec le code « {code} »."})
            return
        room.add(c)
        room.start_pair()

    def _on_leave_room(self, c, msg):
        room = c.room
        if room is None:
            return
        if room.state == "playing":
            room.player_left(c, "leave")
        else:
            room.detach(c)

    # -- tournois
    def _on_t_create(self, c, msg):
        if not self._free(c):
            return
        if len(self.tournaments) >= MAX_TOURNAMENTS:
            c.send({"type": "error", "msg": "Trop de tournois en cours."})
            return
        size = msg.get("max") if msg.get("max") in TOURNAMENT_SIZES else 8
        t = Tournament(self, self.new_code(), clean_name(msg.get("name"), "Tournoi"),
                       c, size, bool(msg.get("public", True)))
        self.tournaments[t.code] = t
        logger.info("[Tournoi %s] « %s » créé par %s (%d places)", t.code, t.name, c.name, size)
        t.broadcast()

    def _on_t_join(self, c, msg):
        if not self._free(c):
            return
        code = str(msg.get("code", "")).strip().upper()
        t = self.tournaments.get(code)
        if t is None or t.status != "lobby":
            c.send({"type": "error", "msg": f"Aucun tournoi ouvert avec le code « {code} »."})
            return
        if len(t.players) >= t.max:
            c.send({"type": "error", "msg": "Ce tournoi est complet."})
            return
        t.add_player(c)
        t.broadcast()

    def _on_t_start(self, c, msg):
        t = c.tournament
        if t is None or t.host is None or t.host.client is not c or t.status != "lobby":
            return
        if len(t.players) < MIN_PLAYERS:
            c.send({"type": "error", "msg": f"Il faut au moins {MIN_PLAYERS} joueurs."})
            return
        t.start()

    def _on_t_get(self, c, msg):
        if c.tournament is not None:
            c.tournament.send_state(c)

    def _on_t_ready(self, c, msg):
        if c.tournament is not None:
            c.tournament.ready(c)

    def _on_t_leave(self, c, msg):
        if c.tournament is not None:
            c.tournament.player_gone(c)
        c.send({"type": "cancelled"})

    # -- surveillance périodique
    def tick(self, now=None):
        with self.lock:
            now = self.clock() if now is None else now
            for c in list(self.clients):
                if now - c.last_seen > IDLE_TIMEOUT:
                    logger.info("[Serveur] %s : inactif, déconnecté", c.name)
                    c.close()
            for key, e in list(self.grace.items()):
                if now >= e["until"]:
                    self._expire(key, e)
            rooms = {id(c.room): c.room for c in self.clients if c.room is not None}
            for room in list(rooms.values()):
                room.tick(now)
            for t in list(self.tournaments.values()):
                t.tick(now)
            for key in [k for k, (ts, _m) in self.lost.items() if now - ts > LOST_TTL]:
                del self.lost[key]


# ══════════════════════════════════════════════════════════════════════════
#  TLS
# ══════════════════════════════════════════════════════════════════════════
def make_tls_context(certfile, keyfile=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile, keyfile or None)
    return ctx


def tls_context_from_env(env=None):
    """Contexte TLS serveur d'après CHESS_TLS_CERT / CHESS_TLS_KEY, ou None (pas de TLS)."""
    env = os.environ if env is None else env
    cert, key = env.get("CHESS_TLS_CERT", "").strip(), env.get("CHESS_TLS_KEY", "").strip()
    if not cert and not key:
        return None
    if not cert:
        raise ValueError("CHESS_TLS_KEY défini sans CHESS_TLS_CERT")
    return make_tls_context(cert, key or None)


def _negotiate(conn, ctx, allow_plain):
    """Avec TLS activé : reconnaît un ClientHello (octet 0x16) ; sinon connexion en clair
    seulement si allow_plain. Retourne la socket à utiliser ou None."""
    conn.settimeout(10)
    first = conn.recv(1, socket.MSG_PEEK)
    if not first:
        return None
    if first == b"\x16":
        return ctx.wrap_socket(conn, server_side=True)
    if allow_plain:
        return conn
    logger.info("connexion en clair refusée (TLS exigé)")
    return None


# ══════════════════════════════════════════════════════════════════════════
#  Serveur TCP
# ══════════════════════════════════════════════════════════════════════════
def serve_client(hub, conn, addr, tls=None, allow_plain=True):
    raw = conn
    ip = addr[0] if addr else "?"
    if not hub.ip_acquire(ip):
        raw.close()
        return
    c = None
    try:
        if tls is not None:
            conn = _negotiate(conn, tls, allow_plain)
            if conn is None:
                return
        c = Client(conn, addr, hub.clock)
        threading.Thread(target=c._writer, daemon=True).start()
        conn.settimeout(30)                       # le "join" doit arriver vite
        line = c.recv_line()
        if not line:
            return
        msg = json.loads(line)
        if not isinstance(msg, dict) or msg.get("type") != "join":
            return
        conn.settimeout(None)
        if not hub.client_joined(c, msg):
            c.close(flush=True)                   # le message d'erreur part avant la fermeture
            return
        logger.info("[Serveur] %s connecté (%s)", c.name, ip)
        while c.alive:
            line = c.recv_line()
            if line is None:
                break
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                logger.debug("ligne JSON invalide de %s ignorée", c.name)
                continue
            if isinstance(msg, dict):
                hub.handle(c, msg)
    except (ValueError, OSError):
        # déconnexion brutale, handshake TLS raté ou premier message illisible : sans gravité
        logger.debug("connexion %s interrompue", addr, exc_info=True)
    except Exception:                             # ne jamais faire tomber le serveur
        logger.exception("erreur inattendue avec le client %s", addr)
    finally:
        if c is not None:
            hub.client_left(c)
            c.close()
        else:
            try:
                raw.close()
            except OSError:
                logger.debug("fermeture de la socket %s", addr)
        hub.ip_release(ip)


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


class Server:
    """tls : None = d'après l'environnement (CHESS_TLS_CERT/KEY), False = jamais, ou un SSLContext.
    allow_plain : accepter aussi le clair quand TLS est actif (défaut : CHESS_ALLOW_PLAINTEXT, sinon non)."""

    def __init__(self, host="0.0.0.0", port=DEFAULT_PORT, db_path=None, tls=None,
                 allow_plain=None, store=None, clock=time.time):
        self.host, self.port = host, port
        if tls is None:
            tls = tls_context_from_env()
        self.tls = tls or None
        self.allow_plain = (allow_plain if allow_plain is not None
                            else _env_flag("CHESS_ALLOW_PLAINTEXT", self.tls is None))
        if store is None:
            store = Store(db_path or os.environ.get("CHESS_DB", DEFAULT_DB))
        self.hub = Hub(store=store, clock=clock)
        self._sock = None
        self._stop = threading.Event()

    def _maintenance(self):
        last_ping = time.time()
        while not self._stop.wait(1):
            try:
                self.hub.tick()
                if time.time() - last_ping >= PING_INTERVAL:
                    last_ping = time.time()
                    with self.hub.lock:
                        for c in list(self.hub.clients):
                            c.send({"type": "ping"})
            except Exception:                     # la maintenance ne doit jamais s'arrêter
                logger.exception("erreur de maintenance")

    def _bind(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self.host, self.port))
        except OSError:
            sock.close()
            raise
        sock.listen(50)
        self.port = sock.getsockname()[1]         # utile avec port=0
        self._sock = sock
        return sock

    def start_background(self):
        """Démarre le serveur dans des threads (serveur intégré à l'application).
        Lève OSError si le port est déjà utilisé."""
        sock = self._bind()
        threading.Thread(target=self._maintenance, daemon=True).start()
        threading.Thread(target=self._accept_loop, args=(sock,), daemon=True).start()

    def stop(self):
        self._stop.set()
        try:
            if self._sock is not None:
                self._sock.close()
        except OSError:
            logger.warning("fermeture de la socket d'écoute", exc_info=True)

    def _accept_loop(self, sock):
        while True:
            try:
                conn, addr = sock.accept()
            except OSError:
                return                            # socket fermée : arrêt normal
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except OSError:
                logger.warning("options socket refusées pour %s", addr, exc_info=True)
            threading.Thread(target=serve_client, args=(self.hub, conn, addr),
                             kwargs={"tls": self.tls, "allow_plain": self.allow_plain},
                             daemon=True).start()

    def run(self):
        sock = self._bind()
        threading.Thread(target=self._maintenance, daemon=True).start()

        print("=" * 52)
        print("  Serveur d'échecs démarré")
        print(f"  Écoute sur     : {self.host}:{self.port}"
              + ("  (TLS" + (", clair toléré)" if self.allow_plain else ")") if self.tls else "  (sans TLS)"))
        print(f"  Base de données: {self.hub.store.path}")
        print(f"  Adresse locale : {local_ip()}:{self.port} (tests en réseau local)")
        print("  Les joueurs utilisent l'adresse publique définie dans server_config.py")
        print("=" * 52)
        try:
            self._accept_loop(sock)
        except KeyboardInterrupt:
            print("\nServeur arrêté.")
        finally:
            self.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serveur d'échecs en ligne")
    env_port = int(_env_num("PORT", DEFAULT_PORT, int))   # beaucoup d'hébergeurs fournissent PORT
    parser.add_argument("--port", type=int, default=env_port,
                        help=f"Port d'écoute (défaut : {env_port})")
    parser.add_argument("--db", default=None, help="Fichier SQLite (défaut : $CHESS_DB ou chess_server.db)")
    parser.add_argument("--leaderboard", nargs="?", type=int, const=10, metavar="N",
                        help="affiche le top N du classement Elo puis quitte")
    parser.add_argument("--log-level", default=os.environ.get("CHESS_LOG_LEVEL", "INFO"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = args.db or os.environ.get("CHESS_DB", DEFAULT_DB)
    if args.leaderboard is not None:
        store = Store(db)
        for i, r in enumerate(store.leaderboard(args.leaderboard), 1):
            print(f"{i:>3}. {r['name']:<24} {r['elo']:>5}  ({r['games']} parties, "
                  f"{r['wins']}V {r['draws']}N {r['losses']}D)")
        return
    Server(port=args.port, db_path=db).run()


if __name__ == "__main__":
    main()
