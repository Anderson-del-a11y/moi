"""
online.py — Mode « En ligne » : connexion, salon, parties à 2 et tournois
=========================================================================
  connection_screen(win, clock) -> NetworkClient connecté, ou None
  run(win, clock, net)          -> "game" (une partie démarre : net.color/opponent/label
                                   sont renseignés), "back" (le joueur quitte le salon)
                                   ou "lost" (connexion perdue)

Le serveur (server.py) pilote tout : cet écran ne fait qu'envoyer des demandes
(partie rapide, créer / rejoindre, tournoi…) et afficher les réponses.
"""
import json
import logging
import os
import time

import pygame

import display
from constants import BORDER_OUTER, COLOR_GOLD
from ui import (InputBox, Button, Segmented, make_font, fit_text, draw_checkerboard_bg,
                draw_panel, draw_title, TEXT_DIM, TEXT_MID, TEXT_LIGHT, OK_GREEN, ERR_RED)

logger = logging.getLogger("chess.online")

DEFAULT_PORT = 5555  # (conservé pour compatibilité ; l'adresse réelle est dans server_config.py)
PREFS_FILE = os.path.join(os.path.expanduser("~"), ".echecs_online.json")


def _load_prefs():
    try:
        with open(PREFS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}                              # première utilisation : normal
    except (OSError, ValueError):
        logger.warning("préférences illisibles (%s) : ignorées", PREFS_FILE, exc_info=True)
        return {}


def _save_prefs(**kw):
    try:
        prefs = _load_prefs()
        prefs.update(kw)
        fd = os.open(PREFS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # contient des jetons
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(prefs, f)
    except OSError:
        logger.warning("préférences non enregistrées (%s)", PREFS_FILE, exc_info=True)


def _token_slot(host, port, name):
    return f"{host}:{port}|{name.strip().casefold()}"


def _get_token(host, port, name):
    tokens = _load_prefs().get("tokens")
    return tokens.get(_token_slot(host, port, name)) if isinstance(tokens, dict) else None


def _remember_token(net):
    """Range le jeton de session reçu du serveur (reprise de session / pseudo protégé)."""
    params = getattr(net, "_params", None)
    if not net.token or not params:
        return
    host, port, name = params[0], params[1], params[2]
    prefs = _load_prefs()
    tokens = prefs.get("tokens") if isinstance(prefs.get("tokens"), dict) else {}
    if tokens.get(_token_slot(host, port, name)) != net.token:
        tokens[_token_slot(host, port, name)] = net.token
        _save_prefs(tokens=tokens)


# ══════════════════════════════════════════════════════════════════════════
#  Écran de connexion au serveur
# ══════════════════════════════════════════════════════════════════════════
def _parse_server(text, def_host, def_port):
    """'host', 'host:port' ou vide -> (host, port)."""
    t = (text or "").strip()
    if not t:
        return def_host, def_port
    host, sep, p = t.rpartition(":")
    if sep and p.isdigit() and host:
        return host.strip(), int(p)
    return t, def_port


def _split_scheme(text):
    """'tls://hote:port' -> ('hote:port', True) ; 'tcp://…' -> (…, False) ; sinon (texte, None)."""
    t = (text or "").strip()
    for scheme, tls in (("tls://", True), ("tcp://", False)):
        if t.lower().startswith(scheme):
            return t[len(scheme):], tls
    return t, None


_LOCAL_SERVER = None


def start_local_server(port):
    """Lance le serveur dans l'application (si pas déjà lancé). Retourne l'IP locale."""
    global _LOCAL_SERVER
    import server as srv
    if _LOCAL_SERVER is None or _LOCAL_SERVER.port != port:
        if _LOCAL_SERVER is not None:
            _LOCAL_SERVER.stop()
        db = os.environ.get("CHESS_DB") or os.path.join(os.path.expanduser("~"), ".echecs_local_server.db")
        s = srv.Server(port=port, db_path=db, tls=False)   # serveur local : clair, pour les amis du même réseau
        s.start_background()
        _LOCAL_SERVER = s
    return srv.local_ip()


def _hosted_info_screen(win, clock, hosting):
    """Affiche l'adresse à communiquer aux autres joueurs."""
    ip, port = hosting
    W, H = win.get_size()
    cx = W // 2
    f_title, f_big, f_txt, f_btn = make_font(32, True), make_font(40, True), make_font(17), make_font(18, True)
    btn = Button(cx - 110, H // 2 + 110, 220, 44, f_btn, "Continuer")
    while True:
        clock.tick(60)
        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            if btn.handle_event(event) or (event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN):
                return
        win.fill(BORDER_OUTER)
        draw_checkerboard_bg(win, W, H)
        panel = pygame.Rect(cx - 280, H // 2 - 170, 560, 340)
        draw_panel(win, panel)
        draw_title(win, f_title, "Serveur lancé", cx, panel.y + 40, 170)
        lines = ["Vos amis doivent saisir cette adresse",
                 "dans le champ « Serveur » (même Wi-Fi) :"]
        for i, t in enumerate(lines):
            m = f_txt.render(t, True, TEXT_MID)
            win.blit(m, m.get_rect(center=(cx, panel.y + 90 + i * 26)))
        a = f_big.render(f"{ip}:{port}", True, OK_GREEN)
        win.blit(a, a.get_rect(center=(cx, panel.y + 190)))
        n = f_txt.render("Gardez l'application ouverte pendant les parties.", True, TEXT_DIM)
        win.blit(n, n.get_rect(center=(cx, panel.y + 235)))
        btn.draw(win)
        display.present()


def connection_screen(win, clock):
    """Saisie du pseudo puis connexion au serveur officiel (adresse fixe, voir server_config.py).
    Retourne un NetworkClient connecté ou None."""
    from network import NetworkClient
    from server_config import get_server

    def_host, def_port = get_server()
    W, H = win.get_size()
    cx = W // 2
    f_title, f_label = make_font(36, True), make_font(17, True)
    f_input, f_btn = make_font(20), make_font(18, True)
    f_small = make_font(13)

    prefs = _load_prefs()
    box_w, box_h = 280, 42
    name_box = InputBox(cx - box_w // 2, H // 2 - 30, box_w, box_h, f_input,
                        "Mon pseudo", max_chars=16)
    name_box.text = prefs.get("name", "")
    name_box.active = True
    # Serveur modifiable (tests en réseau local, serveur perso…) : "adresse" ou "adresse:port"
    srv_box = InputBox(cx - box_w // 2, H // 2 + 46, box_w, box_h, f_input,
                       "adresse:port", max_chars=60)
    srv_box.text = (f"{def_host}:{def_port}" if os.environ.get("CHESS_SERVER_HOST")
                    else prefs.get("server") or f"{def_host}:{def_port}")

    btn_connect = Button(cx - 215, H // 2 + 112, 210, 42, f_btn, "Se connecter")
    btn_host    = Button(cx + 5,   H // 2 + 112, 210, 42, f_btn, "Héberger ici")
    btn_back    = Button(cx - 60,  H // 2 + 168, 120, 34, f_btn, "Retour")

    state, msg = "idle", ""
    hosting = None
    while True:
        dt = clock.tick(60)

        if state == "host_now":
            _h, hp = _parse_server(srv_box.text, def_host, def_port)
            try:
                ip = start_local_server(hp)
                hosting = (ip, hp)
                state = "connecting"
            except Exception as e:      # affiché à l'utilisateur ; le détail va dans le journal
                logger.exception("démarrage du serveur local impossible")
                state, msg = "error", f"Impossible de démarrer le serveur : {e}"

        if state == "connect_now":
            name = name_box.get_value().strip() or "Joueur"
            srv_text, force_tls = _split_scheme(srv_box.text)
            host, port = _parse_server(srv_text, def_host, def_port)
            if hosting:
                host, force_tls = "127.0.0.1", False
            net = NetworkClient()
            ok, err = net.connect(host, port, name, lobby=True, use_tls=force_tls,
                                  token=_get_token(host, port, name))
            if ok:
                ok, err = net.wait_join()
            if ok:
                _remember_token(net)
                if not hosting:
                    _save_prefs(name=name_box.text.strip(),
                                server=("tls://" if force_tls else "") + f"{host}:{port}")
                else:
                    _save_prefs(name=name_box.text.strip())
                    _hosted_info_screen(win, clock, hosting)
                return net
            state, msg = "error", err
            hosting = None

        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_RETURN and state in ("idle", "error"):
                    state = "connecting"
            name_box.handle_event(event)
            srv_box.handle_event(event)
            if btn_back.handle_event(event):
                return None
            if btn_connect.handle_event(event) and state in ("idle", "error"):
                state = "connecting"
            if btn_host.handle_event(event) and state in ("idle", "error"):
                state = "host_now"

        name_box.update(dt)
        srv_box.update(dt)

        win.fill(BORDER_OUTER)
        draw_checkerboard_bg(win, W, H)
        vw, vh = 500, 460
        panel = pygame.Rect(cx - vw // 2, H // 2 - 240, vw, vh)
        draw_panel(win, panel)
        draw_title(win, f_title, "Jeu en ligne", cx, panel.y + 40, 160)

        win.blit(f_label.render("Pseudo", True, TEXT_MID), (cx - box_w // 2, H // 2 - 56))
        name_box.draw(win)
        win.blit(f_label.render("Serveur", True, TEXT_MID), (cx - box_w // 2, H // 2 + 22))
        srv_box.draw(win)

        if state == "connecting":
            m = f_small.render("Connexion au serveur…", True, OK_GREEN)
        elif state == "error":
            m = f_small.render(fit_text(f_small, msg, vw - 40), True, ERR_RED)
        else:
            m = f_small.render("Choisissez un pseudo puis connectez-vous", True, TEXT_DIM)
        win.blit(m, m.get_rect(center=(cx, H // 2 + 96)))

        if state in ("idle", "error"):
            btn_connect.draw(win)
            btn_host.draw(win)
        btn_back.draw(win)
        hint = f_small.render("Même serveur pour tous les joueurs (IP locale pour un test en réseau)", True, (70, 52, 22))
        win.blit(hint, hint.get_rect(center=(cx, panel.bottom - 14)))
        display.present()

        if state == "connecting":      # le dessin ci-dessus est affiché avant l'appel bloquant
            state = "connect_now"


# ══════════════════════════════════════════════════════════════════════════
#  Salon : menu, attente, tournoi
# ══════════════════════════════════════════════════════════════════════════
class OnlineUI:
    def __init__(self, win, clock, net):
        self.win, self.clock, self.net = win, clock, net
        self.W, self.H = win.get_size()
        W, H = self.W, self.H
        self.cx = W // 2
        self.pw, self.ph = min(W - 40, 920), min(H - 40, 660)
        self.panel = pygame.Rect((W - self.pw) // 2, (H - self.ph) // 2, self.pw, self.ph)

        self.f_title, self.f_h = make_font(34, True), make_font(20, True)
        self.f_txt, self.f_small = make_font(17), make_font(14)
        self.f_btn, self.f_big = make_font(20, True), make_font(68, True)

        self.state = "menu"      # menu | wait_quick | wait_room | t_lobby | t_view
        self.dialog = None       # None | create_room | join_code | create_tournament
        self.rooms, self.tours = [], []
        self.room_code = None
        self.room_public = True
        self.t = None
        self.online_n = 0
        self.msg, self.msg_col, self.msg_until = "", TEXT_MID, 0
        self.confirm_until = 0
        self._row_rects = []

        px, py = self.panel.x, self.panel.y
        bw, bh = 330, 74
        x0, y0 = px + 36, py + 120
        self.menu_btns = {
            "quick":  Button(x0, y0,            bw, bh, self.f_btn, "Partie rapide", "Adversaire au hasard", self.f_small),
            "create": Button(x0, y0 + (bh + 14), bw, bh, self.f_btn, "Créer une partie", "Jouer avec un ami", self.f_small),
            "code":   Button(x0, y0 + (bh + 14) * 2, bw, bh, self.f_btn, "Rejoindre par code", "Code à 4 caractères", self.f_small),
            "tour":   Button(x0, y0 + (bh + 14) * 3, bw, bh, self.f_btn, "Créer un tournoi", "Élimination directe", self.f_small),
        }
        self.btn_back = Button(x0, py + self.ph - 64, 200, 40, self.f_btn, "Quitter le salon")
        self.btn_cancel = Button(self.cx - 100, py + self.ph - 90, 200, 44, self.f_btn, "Annuler")
        self.btn_start = Button(self.cx - 130, py + self.ph - 132, 260, 46, self.f_btn, "Lancer le tournoi")
        self.btn_leave_t = Button(self.cx - 150, py + self.ph - 64, 300, 40, self.f_btn, "Quitter le tournoi")

        # Boîtes de dialogue
        dw = 540
        self.dlg = {}
        for name, dh in (("create_room", 340), ("join_code", 250), ("create_tournament", 440)):
            self.dlg[name] = pygame.Rect(self.cx - dw // 2, H // 2 - dh // 2, dw, dh)
        r = self.dlg["create_room"]
        self.seg_color = Segmented(r.x + 40, r.y + 100, dw - 80, 40, self.f_txt,
                                   [("Blancs", "white"), ("Noirs", "black"), ("Hasard", "random")], 2)
        self.seg_vis_room = Segmented(r.x + 40, r.y + 188, dw - 80, 40, self.f_txt,
                                      [("Publique", True), ("Privée", False)], 0)
        self.dlg_ok_room = Button(r.x + 40, r.bottom - 66, 220, 44, self.f_btn, "Créer")
        self.dlg_no_room = Button(r.right - 200 - 40 + 0, r.bottom - 66, 200, 44, self.f_btn, "Annuler")
        r = self.dlg["join_code"]
        self.code_box = InputBox(r.centerx - 130, r.y + 96, 260, 50, self.f_h, "CODE", max_chars=4, upper=True)
        self.dlg_ok_code = Button(r.x + 40, r.bottom - 66, 220, 44, self.f_btn, "Rejoindre")
        self.dlg_no_code = Button(r.right - 200 - 40, r.bottom - 66, 200, 44, self.f_btn, "Annuler")
        r = self.dlg["create_tournament"]
        self.t_name_box = InputBox(r.x + 40, r.y + 100, dw - 80, 44, self.f_txt, "Nom du tournoi", max_chars=24)
        self.seg_size = Segmented(r.x + 40, r.y + 192, dw - 80, 40, self.f_txt,
                                  [("4 joueurs", 4), ("8 joueurs", 8), ("16 joueurs", 16)], 1)
        self.seg_vis_t = Segmented(r.x + 40, r.y + 280, dw - 80, 40, self.f_txt,
                                   [("Publique", True), ("Privée", False)], 0)
        self.dlg_ok_t = Button(r.x + 40, r.bottom - 66, 220, 44, self.f_btn, "Créer")
        self.dlg_no_t = Button(r.right - 200 - 40, r.bottom - 66, 200, 44, self.f_btn, "Annuler")

        # Reprise : retour d'une partie (tournoi en cours ?) ou première arrivée
        net.color = None
        net.send({"type": "leave_room"})
        if net.in_tournament:
            self.state = "t_view"
            net.send({"type": "t_get"})
        else:
            net.send({"type": "list"})

    # ------------------------------------------------------------------ #
    def say(self, text, col=ERR_RED, secs=4.0):
        self.msg, self.msg_col, self.msg_until = text, col, time.time() + secs

    def _send(self, **kw):
        self.net.send(kw)

    # ------------------------------------------------------------------ #
    #  Messages du serveur                                                #
    # ------------------------------------------------------------------ #
    def process_net(self):
        net = self.net
        for m in net.poll_all():
            t = m.get("type")
            if t == "disconnected":
                return "lost"
            if t == "lobby":
                self.online_n = m.get("online", 0)
                _remember_token(net)
            elif t == "reconnecting":
                self.say("Connexion perdue — reconnexion…", TEXT_MID, 6)
            elif t == "reconnected":
                self.say("Reconnecté.", OK_GREEN, 3)
            elif t == "rooms":
                self.rooms, self.tours = m.get("rooms", []), m.get("tournaments", [])
            elif t == "room_created":
                self.room_code, self.room_public = m["code"], m.get("public", True)
                self.state = "wait_room"
            elif t == "cancelled":
                if self.state in ("wait_quick", "wait_room"):
                    self.state = "menu"
            elif t == "error":
                self.say(m.get("msg", "Erreur"))
                if self.state in ("wait_quick", "wait_room"):
                    self.state = "menu"
            elif t == "welcome":
                net.color = m["color"]
                net.opponent = m.get("opponent", "Adversaire")
                net.label = m.get("label", "")
            elif t == "start":
                if net.color is not None:
                    return "game"
            elif t == "tournament":
                self.t = m
                net.in_tournament = True
                self.dialog = None
                self.state = "t_lobby" if m["status"] == "lobby" else "t_view"
                me = m.get("me", {})
                mt = me.get("match")
                if self.state == "t_view" and mt and mt["state"] == "pending" and not mt["ready"]:
                    self._send(type="t_ready")           # on se présente automatiquement
            elif t == "tournament_closed":
                self.t, net.in_tournament, self.state = None, False, "menu"
                self.say(m.get("reason", "Tournoi fermé."), TEXT_MID)
        if not net.connected:
            return "lost"
        return None

    # ------------------------------------------------------------------ #
    #  Événements                                                         #
    # ------------------------------------------------------------------ #
    def handle_event(self, e):
        if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
            if self.dialog:
                self.dialog = None
            elif self.state in ("wait_quick", "wait_room"):
                self._cancel_wait()
            return None

        if self.dialog:
            return self._dialog_event(e)
        if self.state == "menu":
            return self._menu_event(e)
        if self.state in ("wait_quick", "wait_room"):
            if self.btn_cancel.handle_event(e):
                self._cancel_wait()
        elif self.state == "t_lobby":
            self._t_lobby_event(e)
        elif self.state == "t_view":
            self._t_view_event(e)
        return None

    def _cancel_wait(self):
        self._send(type="cancel")
        self.state = "menu"
        self._send(type="list")

    def _menu_event(self, e):
        b = self.menu_btns
        if b["quick"].handle_event(e):
            self._send(type="quick")
            self.state = "wait_quick"
        elif b["create"].handle_event(e):
            self.dialog = "create_room"
        elif b["code"].handle_event(e):
            self.dialog = "join_code"
            self.code_box.text, self.code_box.active = "", True
            display.show_keyboard(True)
        elif b["tour"].handle_event(e):
            self.dialog = "create_tournament"
            if not self.t_name_box.text:
                self.t_name_box.text = f"Tournoi de {self.net.my_name}"[:24]
        elif self.btn_back.handle_event(e):
            self.net.disconnect()
            return "back"
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for rect, kind, code in self._row_rects:
                if rect.collidepoint(e.pos):
                    self._send(type="join_room" if kind == "room" else "t_join", code=code)
                    self.say("Connexion…", OK_GREEN, 3)
        return None

    def _dialog_event(self, e):
        d = self.dialog
        if d == "create_room":
            self.seg_color.handle_event(e)
            self.seg_vis_room.handle_event(e)
            if self.dlg_ok_room.handle_event(e):
                self._send(type="create_room", public=self.seg_vis_room.value,
                           color=self.seg_color.value)
                self.dialog, self.state = None, "wait_room"
                self.room_code = None
            elif self.dlg_no_room.handle_event(e):
                self.dialog = None
        elif d == "join_code":
            self.code_box.handle_event(e)
            go = self.dlg_ok_code.handle_event(e) or (
                e.type == pygame.KEYDOWN and e.key == pygame.K_RETURN)
            if go:
                code = self.code_box.text.strip()
                if len(code) < 4:
                    self.say("Entrez le code à 4 caractères.")
                else:
                    self._send(type="join_room", code=code)
                    self.dialog = None
                    self.say("Connexion…", OK_GREEN, 3)
            elif self.dlg_no_code.handle_event(e):
                self.dialog = None
        elif d == "create_tournament":
            self.t_name_box.handle_event(e)
            self.seg_size.handle_event(e)
            self.seg_vis_t.handle_event(e)
            if self.dlg_ok_t.handle_event(e):
                self._send(type="t_create", name=self.t_name_box.get_value(),
                           max=self.seg_size.value, public=self.seg_vis_t.value)
                self.dialog = None
            elif self.dlg_no_t.handle_event(e):
                self.dialog = None
        return None

    def _t_lobby_event(self, e):
        t = self.t
        if t is None:
            return
        n = len(t["players"])
        self.btn_start.enabled = t["me"]["host"] and n >= 3
        if t["me"]["host"] and self.btn_start.handle_event(e):
            self._send(type="t_start")
        if self.btn_leave_t.handle_event(e):
            self._leave_tournament()

    def _t_view_event(self, e):
        t = self.t
        if t is None:
            return
        if self.btn_leave_t.handle_event(e):
            me = t["me"]
            active = t["status"] == "running" and not me["out"]
            if active and time.time() > self.confirm_until:
                self.confirm_until = time.time() + 3        # 1er clic : demande confirmation
            else:
                self._leave_tournament()

    def _leave_tournament(self):
        self._send(type="t_leave")
        self.t, self.net.in_tournament, self.state = None, False, "menu"
        self.confirm_until = 0
        self._send(type="list")

    # ------------------------------------------------------------------ #
    #  Boucle                                                             #
    # ------------------------------------------------------------------ #
    def run(self):
        last_list = time.time()
        while True:
            dt = self.clock.tick(60)
            res = self.process_net()
            if res:
                return res
            now = time.time()
            if self.state == "menu" and not self.dialog and now - last_list > 2:
                self._send(type="list")
                last_list = now
            for e in display.get_events():
                if e.type == pygame.QUIT:
                    pygame.quit()
                    raise SystemExit
                res = self.handle_event(e)
                if res:
                    return res
            for box in (self.code_box, self.t_name_box):
                box.update(dt)
            self.draw()

    # ------------------------------------------------------------------ #
    #  Dessin                                                             #
    # ------------------------------------------------------------------ #
    def _text(self, font, s, col, **pos):
        surf = font.render(s, True, col)
        self.win.blit(surf, surf.get_rect(**pos))
        return surf

    def draw(self):
        win = self.win
        win.fill(BORDER_OUTER)
        draw_checkerboard_bg(win, self.W, self.H)
        draw_panel(win, self.panel)
        {"menu": self._draw_menu, "wait_quick": self._draw_wait, "wait_room": self._draw_wait,
         "t_lobby": self._draw_t_lobby, "t_view": self._draw_t_view}[self.state]()
        if self.dialog:
            self._draw_dialog()
        display.present()

    def _status_line(self, y):
        if self.msg and time.time() < self.msg_until:
            self._text(self.f_txt, fit_text(self.f_txt, self.msg, self.pw - 60), self.msg_col,
                       center=(self.cx, y))

    # ---- menu
    def _draw_menu(self):
        px, py, pw = self.panel.x, self.panel.y, self.pw
        draw_title(self.win, self.f_title, "Salon en ligne", self.cx, py + 40)
        n = max(self.online_n, 1)
        self._text(self.f_small, f"Connecté en tant que {self.net.my_name}", TEXT_DIM,
                   center=(self.cx, py + 82))
        for b in self.menu_btns.values():
            b.draw(self.win)

        rx, rw = px + 400, pw - 400 - 36
        self._row_rects = []
        y = py + 116
        for title, items, kind in (("Parties ouvertes", self.rooms, "room"),
                                   ("Tournois ouverts", self.tours, "tour")):
            self._text(self.f_h, title, COLOR_GOLD, topleft=(rx, y))
            pygame.draw.line(self.win, (110, 72, 18), (rx, y + 28), (rx + rw, y + 28), 1)
            y += 38
            if not items:
                self._text(self.f_small, "Aucune pour le moment — créez la première !", TEXT_DIM,
                           topleft=(rx + 4, y + 8))
                y += 38
            mouse = display.mouse_pos()
            for it in items[:4]:
                rect = pygame.Rect(rx, y, rw, 36)
                hot = rect.collidepoint(mouse)
                pygame.draw.rect(self.win, (48, 30, 9) if hot else (26, 15, 5), rect, border_radius=8)
                pygame.draw.rect(self.win, (200, 150, 50) if hot else (90, 58, 18), rect, 1, border_radius=8)
                if kind == "room":
                    left = f"{it['host']}"
                    right = "Rejoindre"
                else:
                    left = f"{it['name']}  ·  {it['n']}/{it['max']}  ·  par {it['host']}"
                    right = "Rejoindre"
                r = self.f_small.render(right, True, COLOR_GOLD if hot else TEXT_MID)
                self.win.blit(r, r.get_rect(midright=(rect.right - 12, rect.centery)))
                l = self.f_txt.render(fit_text(self.f_txt, left, rw - r.get_width() - 40), True, TEXT_LIGHT)
                self.win.blit(l, l.get_rect(midleft=(rect.x + 12, rect.centery)))
                self._row_rects.append((rect, kind, it["code"]))
                y += 42
            if len(items) > 4:
                self._text(self.f_small, f"… et {len(items) - 4} autre(s)", TEXT_DIM, topleft=(rx + 4, y))
                y += 22
            y += 14
        self._status_line(py + self.ph - 100)
        self.btn_back.draw(self.win)

    # ---- attente d'un adversaire
    def _draw_wait(self):
        py = self.panel.y
        dots = "." * ((pygame.time.get_ticks() // 450) % 4)
        if self.state == "wait_quick":
            draw_title(self.win, self.f_title, "Partie rapide", self.cx, py + 50)
            self._text(self.f_h, "Recherche d'un adversaire" + dots, TEXT_LIGHT,
                       center=(self.cx, py + self.ph // 2 - 10))
            self._text(self.f_small, "Dès qu'un autre joueur clique sur « Partie rapide », la partie démarre.",
                       TEXT_DIM, center=(self.cx, py + self.ph // 2 + 30))
        else:
            draw_title(self.win, self.f_title, "Partie en attente", self.cx, py + 50)
            self._text(self.f_txt, "Code de la partie", TEXT_MID, center=(self.cx, py + 160))
            box = pygame.Rect(0, 0, 360, 110)
            box.center = (self.cx, py + 245)
            pygame.draw.rect(self.win, (24, 13, 4), box, border_radius=14)
            pygame.draw.rect(self.win, (200, 150, 50), box, 2, border_radius=14)
            code = self.room_code or "····"
            self._text(self.f_big, "  ".join(code) if self.room_code else code, COLOR_GOLD, center=box.center)
            vis = ("Elle apparaît dans la liste « Parties ouvertes » ; vous pouvez aussi donner ce code."
                   if self.room_public else "Partie privée : seul(e) un ami qui a le code peut vous rejoindre.")
            self._text(self.f_small, vis, TEXT_DIM, center=(self.cx, py + 340))
            self._text(self.f_h, "En attente d'un adversaire" + dots, TEXT_LIGHT, center=(self.cx, py + 410))
        self._status_line(self.panel.bottom - 130)
        self.btn_cancel.draw(self.win)

    # ---- tournoi : salle d'attente
    def _draw_t_lobby(self):
        t = self.t
        if t is None:
            return
        py, px = self.panel.y, self.panel.x
        draw_title(self.win, self.f_title, fit_text(self.f_title, t["name"], self.pw - 80), self.cx, py + 40, 200)
        n = len(t["players"])
        vis = "public" if t.get("public") else "privé"
        self._text(self.f_txt, f"Code  {t['code']}   ·   {n}/{t['max']} joueurs   ·   {vis}", TEXT_MID,
                   center=(self.cx, py + 88))
        self._text(self.f_small, "Les autres joueurs rejoignent depuis le salon (liste ou code).", TEXT_DIM,
                   center=(self.cx, py + 114))
        col_w, rows = (self.pw - 120) // 2, 8
        for i, p in enumerate(t["players"]):
            c, r = divmod(i, rows)
            rect = pygame.Rect(px + 60 + c * (col_w + 0), py + 144 + r * 40, col_w - 12, 34)
            me = p["name"] == t["me"]["name"]
            pygame.draw.rect(self.win, (40, 25, 8) if me else (24, 14, 5), rect, border_radius=8)
            pygame.draw.rect(self.win, (200, 150, 50) if me else (90, 58, 18), rect, 1, border_radius=8)
            tag = "  (hôte)" if p["name"] == t["host"] else ""
            self._text(self.f_txt, fit_text(self.f_txt, p["name"] + tag + ("  — vous" if me else ""), rect.w - 20),
                       COLOR_GOLD if me else TEXT_LIGHT, midleft=(rect.x + 12, rect.centery))
        if t["me"]["host"]:
            self.btn_start.enabled = n >= 3
            self.btn_start.draw(self.win)
            if n < 3:
                self._text(self.f_small, "3 joueurs minimum pour lancer le tournoi.", TEXT_DIM,
                           center=(self.cx, self.btn_start.rect.y - 16))
        else:
            self._text(self.f_txt, f"En attente du lancement par {t['host']}…", TEXT_LIGHT,
                       center=(self.cx, self.btn_start.rect.centery))
        self.btn_leave_t.label = "Quitter le tournoi"
        self.btn_leave_t.draw(self.win)

    # ---- tournoi : tableau
    def _draw_t_view(self):
        t = self.t
        if t is None:
            return
        win, py, px = self.win, self.panel.y, self.panel.x
        draw_title(win, self.f_title, fit_text(self.f_title, t["name"], self.pw - 80), self.cx, py + 38, 200)
        me = t["me"]
        mt = me.get("match")
        if me.get("champion") or (t["status"] == "finished" and t["champion"] == me["name"]):
            s, col = "Vous êtes le champion du tournoi !", COLOR_GOLD
        elif t["status"] == "finished":
            s, col = f"Tournoi terminé — champion : {t['champion']}", COLOR_GOLD
        elif mt and mt["state"] == "pending":
            wait = "Connexion à la partie…" if mt["ready"] else "Préparez-vous"
            s, col = f"{mt['label'].capitalize()} contre {mt['opponent']} — {wait}", OK_GREEN
        elif me["out"]:
            s, col = "Vous êtes éliminé(e) — vous pouvez suivre la suite du tournoi.", ERR_RED
        else:
            s, col = "En attente des autres matchs…", TEXT_LIGHT
        self._text(self.f_txt, fit_text(self.f_txt, s, self.pw - 60), col, center=(self.cx, py + 84))

        rounds, labels = t["rounds"], t["labels"]
        area = pygame.Rect(px + 24, py + 140, self.pw - 48, self.ph - 140 - 84)
        n_r = len(rounds)
        col_w = area.w / n_r
        box_w, box_h = int(col_w) - 26, 46
        centers = []
        for r, rnd in enumerate(rounds):
            slot_h = area.h / len(rnd)
            self._text(self.f_small, labels[r].capitalize(), TEXT_MID,
                       center=(int(area.x + col_w * r + col_w / 2) - 8, area.y - 18))
            cs = []
            for i, m in enumerate(rnd):
                cy = int(area.y + slot_h * i + slot_h / 2)
                rect = pygame.Rect(int(area.x + col_w * r), cy - box_h // 2, box_w, box_h)
                cs.append(rect)
                self._draw_match(rect, m, me["name"])
            centers.append(cs)
        for r in range(n_r - 1):                       # traits vers le tour suivant
            for i, rect in enumerate(centers[r]):
                nxt = centers[r + 1][i // 2]
                mid = rect.right + 13
                pygame.draw.line(win, (110, 72, 18), rect.midright, (mid, rect.centery), 1)
                pygame.draw.line(win, (110, 72, 18), (mid, rect.centery), (mid, nxt.centery), 1)
                pygame.draw.line(win, (110, 72, 18), (mid, nxt.centery), nxt.midleft, 1)

        active = t["status"] == "running" and not me["out"]
        confirming = active and time.time() < self.confirm_until
        self.btn_leave_t.label = ("Cliquez encore pour confirmer" if confirming
                                  else "Abandonner le tournoi" if active else "Quitter le tournoi")
        self.btn_leave_t.draw(win)

    def _draw_match(self, rect, m, me_name):
        win = self.win
        live = m["state"] in ("pending", "playing")
        mine = me_name in (m["a"], m["b"]) and m["state"] != "done"
        pygame.draw.rect(win, (30, 18, 6), rect, border_radius=7)
        border = COLOR_GOLD if mine else (OK_GREEN if live else (90, 58, 18))
        pygame.draw.rect(win, border, rect, 2 if (mine or live) else 1, border_radius=7)
        for k, key in enumerate(("a", "b")):
            name = m[key]
            if name is None:
                txt = "qualifié d'office" if (key == "b" and m["bye"]) else "—"
                col = (95, 75, 40)
            else:
                txt = name
                if m["winner"] == name:
                    col = COLOR_GOLD
                elif m["winner"]:
                    col = (110, 85, 50)
                else:
                    col = TEXT_LIGHT
            s = self.f_small.render(fit_text(self.f_small, txt, rect.w - 22), True, col)
            win.blit(s, (rect.x + 8, rect.y + 4 + k * 20))
        if m["state"] == "playing":
            pygame.draw.circle(win, OK_GREEN, (rect.right - 9, rect.centery), 4)

    # ---- fenêtres de dialogue
    def _draw_dialog(self):
        win = self.win
        veil = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        veil.fill((0, 0, 0, 170))
        win.blit(veil, (0, 0))
        r = self.dlg[self.dialog]
        draw_panel(win, r, 16)
        cx = r.centerx
        if self.dialog == "create_room":
            draw_title(win, self.f_h, "Créer une partie", cx, r.y + 36, 150)
            self._text(self.f_txt, "Votre couleur", TEXT_MID, topleft=(r.x + 40, r.y + 72))
            self.seg_color.draw(win)
            self._text(self.f_txt, "Visibilité", TEXT_MID, topleft=(r.x + 40, r.y + 160))
            self.seg_vis_room.draw(win)
            self._text(self.f_small, "Publique : visible dans la liste.  Privée : il faut le code.", TEXT_DIM,
                       topleft=(r.x + 40, r.y + 236))
            self.dlg_ok_room.draw(win)
            self.dlg_no_room.draw(win)
        elif self.dialog == "join_code":
            draw_title(win, self.f_h, "Rejoindre par code", cx, r.y + 36, 150)
            self._text(self.f_txt, "Entrez le code donné par votre ami", TEXT_MID, center=(cx, r.y + 78))
            self.code_box.draw(win)
            self._status_line(r.y + 170)
            self.dlg_ok_code.draw(win)
            self.dlg_no_code.draw(win)
        else:
            draw_title(win, self.f_h, "Créer un tournoi", cx, r.y + 36, 150)
            self._text(self.f_txt, "Nom du tournoi", TEXT_MID, topleft=(r.x + 40, r.y + 72))
            self.t_name_box.draw(win)
            self._text(self.f_txt, "Nombre de places", TEXT_MID, topleft=(r.x + 40, r.y + 164))
            self.seg_size.draw(win)
            self._text(self.f_txt, "Visibilité", TEXT_MID, topleft=(r.x + 40, r.y + 252))
            self.seg_vis_t.draw(win)
            self._text(self.f_small, "Vous lancez le tournoi quand tout le monde est là (3 joueurs minimum).",
                       TEXT_DIM, topleft=(r.x + 40, r.y + 336))
            self.dlg_ok_t.draw(win)
            self.dlg_no_t.draw(win)


def run(win, clock, net):
    return OnlineUI(win, clock, net).run()
