"""
network.py — Client réseau pour le jeu d'échecs en ligne
=========================================================
Gère la connexion TCP (ou TLS) au serveur, l'envoi et la réception
des messages dans un thread séparé (non bloquant).

Usage :
    net = NetworkClient()
    ok, err = net.connect("192.168.1.10", 5555, "Alice")
    if ok:
        net.send_move({...})
        msg = net.poll()   # retourne le prochain message ou None

Sécurité / reconnexion
  - TLS : connect(..., use_tls=True) ou réglages de server_config.py (certificat vérifié par défaut).
  - Jeton de session : le serveur en renvoie un dans le message « lobby » (net.token). Le conserver
    (online.py le range dans les préférences) et le repasser à connect(token=...) pour reprendre la
    session / protéger son pseudo.
  - Reconnexion automatique : si la connexion tombe après la première connexion, le client réessaie
    pendant `net.grace` secondes avec son jeton. Messages ajoutés à la file :
        {"type":"reconnecting","grace":N}   connexion perdue, on réessaie (net.connected reste True)
        {"type":"reconnected"}              reconnecté (suivi de « lobby », puis « resync » en partie)
        {"type":"disconnected"}             abandon (délai écoulé, jeton refusé, ou disconnect())
    Les messages envoyés pendant la coupure sont perdus : le client doit s'aligner sur « resync ».
"""

import socket
import ssl
import threading
import json
import logging
import queue
import time

logger = logging.getLogger("chess.network")

DEFAULT_PORT = 5555
TIMEOUT      = 10   # secondes pour la connexion initiale
RECV_TIMEOUT = 0.5  # secondes pour recv non-bloquant
DEFAULT_GRACE = 45  # délai de reconnexion tant que le serveur n'a rien annoncé
FATAL_CODES  = ("invalid_token", "name_taken", "legacy_refused", "name_registered")


def make_ssl_context(verify=True, cafile=None):
    """Contexte TLS client. Vérification du certificat et du nom d'hôte par défaut."""
    if not cafile:
        # Android n'a pas de magasin d'autorités système pour Python : on utilise celui de certifi
        try:
            import certifi
            cafile = certifi.where()
        except Exception:
            cafile = None
    ctx = ssl.create_default_context(cafile=cafile or None)
    if not verify:
        logger.warning("Vérification du certificat TLS DÉSACTIVÉE : connexion non sécurisée")
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


class NetworkClient:
    """
    Client TCP non-bloquant.
    Les messages entrants sont empilés dans une Queue thread-safe.
    """

    def __init__(self):
        self._sock      = None
        self._thread    = None
        self._queue     = queue.Queue()
        self._buf       = ""
        self.connected  = False
        self.color      = None        # "white" ou "black" (attribué par le serveur)
        self.opponent   = "Adversaire"
        self.my_name    = "Moi"       # pseudo du joueur local (stocké lors de connect())
        self.error      = None        # dernière erreur réseau
        self.lobby      = False       # True = connecté au salon (parties à 2, tournois)
        self.label      = ""          # ex. "TOURNOI · FINALE" (affiché dans la partie)
        self.in_tournament = False    # True tant que le joueur est inscrit à un tournoi
        self.token      = None        # jeton de session signé (reçu dans « lobby »)
        self.grace      = DEFAULT_GRACE   # délai de reconnexion annoncé par le serveur
        self.elo        = None        # dernier Elo connu (lobby / rating)
        self.auto_reconnect = True
        self._params    = None        # (host, port, name, lobby, ssl_ctx) pour se reconnecter
        self._closing   = False
        self._fatal     = False
        self._gen       = 0           # génération de connexion : un ancien thread de lecture s'arrête
        self._send_lock = threading.Lock()

    # ------------------------------------------------------------------ #
    #  Connexion                                                           #
    # ------------------------------------------------------------------ #
    def _open(self, host, port, name, lobby, ctx):
        """Ouvre la socket (TLS si ctx), envoie « join » et remplace self._sock. Lève OSError."""
        sock = socket.create_connection((host, port), timeout=TIMEOUT)
        try:
            if ctx is not None:
                sock = ctx.wrap_socket(sock, server_hostname=host)
            sock.settimeout(RECV_TIMEOUT)
            join = {"type": "join", "name": name, "lobby": lobby, "resume": True}
            if self.token:
                join["token"] = self.token
            sock.sendall((json.dumps(join) + "\n").encode())
        except OSError:
            sock.close()
            raise
        with self._send_lock:
            self._sock = sock

    def connect(self, host: str, port: int, player_name: str, lobby: bool = True,
                token: str = None, use_tls: bool = None, verify: bool = None, cafile: str = None):
        """
        Tente de se connecter au serveur.
        lobby=True : mode salon (partie rapide, parties à 2, tournois).
        token : jeton d'une session précédente (reprise / pseudo protégé).
        use_tls / verify / cafile : None = réglages de server_config.py.
        Retourne (True, None) en cas de succès ou (False, message_erreur).
        """
        self._buf = ""
        self._queue = queue.Queue()
        self.color, self.label = None, ""
        self._closing = self._fatal = False
        self.token = token or None
        if use_tls is None:
            from server_config import get_tls
            use_tls, verify_cfg, ca_cfg = get_tls()
            verify = verify_cfg if verify is None else verify
            cafile = cafile or ca_cfg
        ctx = make_ssl_context(True if verify is None else verify, cafile) if use_tls else None
        try:
            self.lobby = lobby
            self._open(host, port, player_name, lobby, ctx)
            self._params = (host, port, player_name, lobby, ctx)
            self.my_name = player_name

            self.connected = True
            self.error     = None

            # Démarrer le thread de réception
            self._gen += 1
            self._thread = threading.Thread(target=self._recv_loop, args=(self._gen,), daemon=True)
            self._thread.start()

            return True, None

        except ssl.SSLCertVerificationError as e:
            logger.warning("certificat refusé par %s:%s : %s", host, port, e)
            return False, f"Certificat du serveur non valide : {e.verify_message or e}"
        except ssl.SSLError as e:
            logger.warning("erreur TLS avec %s:%s : %s", host, port, e)
            return False, f"Erreur TLS (le serveur est-il bien en TLS ?) : {e}"
        except socket.timeout:
            return False, "Délai de connexion dépassé — vérifiez l'adresse et le port."
        except ConnectionRefusedError:
            return False, "Connexion refusée — le serveur est-il lancé ?"
        except OSError as e:
            return False, f"Erreur réseau : {e}"

    def wait_join(self, timeout=5.0):
        """Attend le verdict du serveur après connect() (message « lobby » ou « error »).
        Retourne (True, None) ou (False, message) — la connexion est alors fermée.
        Sans réponse dans le délai on considère la connexion acceptée (anciens serveurs)."""
        end = time.time() + timeout
        while time.time() < end:
            try:
                m = self._queue.get(timeout=0.1)
            except queue.Empty:
                if not self.connected:
                    break
                continue
            t = m.get("type")
            if t == "lobby":
                self._queue.put(m)                 # l'écran suivant le lit aussi (nombre de joueurs)
                return True, None
            if t == "error":
                self.disconnect()
                return False, m.get("msg", "Connexion refusée par le serveur.")
            if t == "disconnected":
                return False, self.error or "Connexion perdue."
        return (self.connected, None if self.connected else (self.error or "Connexion perdue."))

    def disconnect(self):
        self._closing = True
        self.connected = False
        try:
            if self._sock:
                self._sock.close()
        except OSError:
            logger.debug("fermeture de la socket", exc_info=True)

    def _can_reconnect(self):
        return bool(self.auto_reconnect and self.token and self._params and not self._closing
                    and not self._fatal)

    # ------------------------------------------------------------------ #
    #  Envoi                                                               #
    # ------------------------------------------------------------------ #
    def _raw_send(self, msg: dict):
        try:
            data = (json.dumps(msg) + "\n").encode()
            with self._send_lock:            # le thread de réception envoie aussi (pong)
                self._sock.sendall(data)
        except (OSError, AttributeError) as e:
            logger.warning("envoi impossible (%s) : %s", msg.get("type"), e)
            self.error = str(e)
            if self._can_reconnect():
                # on force l'échec de recv : le thread de lecture lance la reconnexion
                try:
                    self._sock.close()
                except (OSError, AttributeError):
                    logger.debug("fermeture de la socket après échec d'envoi", exc_info=True)
            else:
                self.connected = False

    def send(self, msg: dict):
        """Envoie un message brut au serveur (salon, tournoi…)."""
        self._raw_send(msg)

    def send_game_over(self, result: str):
        """Rapporte la fin de partie : 'white', 'black' ou 'draw'."""
        self._raw_send({"type": "game_over", "result": result})

    def send_move(self, move_data: dict):
        """Envoie un coup à l'adversaire via le serveur."""
        self._raw_send({"type": "move", "data": move_data})

    def send_chat(self, text: str):
        """Envoie un message de chat."""
        self._raw_send({"type": "chat", "text": text[:200]})

    def send_resign(self):
        """Signale l'abandon. En mode salon on reste connecté (retour au salon / tournoi)."""
        self._raw_send({"type": "resign"})
        if not self.lobby:
            self.disconnect()

    def send_pong(self):
        self._raw_send({"type": "pong"})

    def request_sync(self):
        """Redemande la position au serveur (réponse : message « resync »)."""
        self._raw_send({"type": "sync"})

    def request_leaderboard(self, n: int = 10):
        """Demande le top N du classement (réponse : message « leaderboard »)."""
        self._raw_send({"type": "leaderboard", "n": n})

    # ------------------------------------------------------------------ #
    #  Réception (thread séparé)                                          #
    # ------------------------------------------------------------------ #
    def _handle_line(self, line):
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            logger.debug("ligne JSON invalide ignorée : %.80r", line)
            return
        if not isinstance(msg, dict):
            return
        t = msg.get("type")
        if t == "ping":                        # répondre automatiquement aux pings
            self.send_pong()
            return
        if t == "lobby":
            if msg.get("token"):
                self.token = msg["token"]
            if isinstance(msg.get("grace"), (int, float)) and msg["grace"] > 0:
                self.grace = msg["grace"]
            self.elo = msg.get("elo", self.elo)
        elif t == "rating":
            self.elo = msg.get("elo", self.elo)
        elif t == "error" and msg.get("code") in FATAL_CODES:
            self._fatal = True                 # inutile de réessayer avec ce jeton / ce pseudo
        self._queue.put(msg)

    def _read_until_lost(self, gen):
        """Lit la socket courante jusqu'à sa perte. Retourne False si on doit s'arrêter net."""
        sock = self._sock
        while self.connected and not self._closing and gen == self._gen:
            try:
                chunk = sock.recv(4096).decode(errors="replace")
            except socket.timeout:
                continue  # pas de données, on réessaie
            except OSError as e:
                self.error = str(e)
                logger.info("connexion perdue : %s", e)
                return True
            if not chunk:
                return True       # le serveur a fermé la connexion
            self._buf += chunk
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                line = line.strip()
                if line:
                    self._handle_line(line)
        return False

    def _try_reconnect(self, gen):
        host, port, name, lobby, ctx = self._params
        self._queue.put({"type": "reconnecting", "grace": self.grace})
        deadline = time.time() + self.grace
        delay = 0.5
        while time.time() < deadline and not self._closing and gen == self._gen:
            try:
                self._buf = ""
                self._open(host, port, name, lobby, ctx)
                self._queue.put({"type": "reconnected"})
                logger.info("reconnecté à %s:%s", host, port)
                return True
            except OSError as e:
                logger.info("reconnexion échouée (%s), nouvel essai", e)
                self.error = str(e)
                time.sleep(delay)
                delay = min(delay * 2, 3)
        return False

    def _recv_loop(self, gen):
        while gen == self._gen:
            try:
                self._read_until_lost(gen)
                if self._closing or gen != self._gen:
                    return
                if self._can_reconnect() and self._try_reconnect(gen):
                    continue
            except Exception:                       # le thread de lecture ne doit jamais mourir en silence
                logger.exception("erreur inattendue dans le thread de réception")
            if gen == self._gen:
                self.connected = False
                self._queue.put({"type": "disconnected"})
            return

    # ------------------------------------------------------------------ #
    #  Interface de lecture                                               #
    # ------------------------------------------------------------------ #
    def poll(self):
        """
        Retourne le prochain message entrant (dict) ou None s'il n'y en a pas.
        Non-bloquant — à appeler dans la boucle de jeu.
        """
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def poll_all(self):
        """Retourne tous les messages en attente (liste)."""
        msgs = []
        while True:
            m = self.poll()
            if m is None:
                break
            msgs.append(m)
        return msgs
