import pygame
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from constants import (
    Width, Height, Rows, Cols, Square, BORDER,
    COLOR_GOLD,
    BORDER_OUTER,
    load_assets,
    WHITE, BLACK,
)
from game import Game
import display
import adventure
from ui import InputBox, Button, draw_checkerboard_bg as _draw_checkerboard_bg
import logging
logger = logging.getLogger(__name__)



# Widgets (InputBox, Button, damier…) : voir ui.py


def name_entry_screen(win, clock):
    """
    Affiche l'écran de saisie des noms.
    Retourne (nom_blanc, nom_noir) quand le joueur clique sur Jouer.
    """
    W, H = win.get_size()

    # Fonts
    pygame.font.init()
    def make_font(size, bold=False):
        for name in ("Palatino Linotype", "Georgia", None):
            try:
                return pygame.font.SysFont(name, size, bold=bold)
            except Exception:
                logger.debug("police indisponible : essai suivant", exc_info=True)

    f_title  = make_font(52, bold=True)
    f_label  = make_font(20, bold=True)
    f_input  = make_font(22)
    f_btn    = make_font(22, bold=True)
    f_sub    = make_font(14)

    cx = W // 2

    # Champs de saisie
    box_w, box_h = 320, 44
    box_white = InputBox(cx - box_w // 2, H // 2 - 40,  box_w, box_h, f_input, "Joueur Blanc")
    box_black = InputBox(cx - box_w // 2, H // 2 + 50,  box_w, box_h, f_input, "Joueur Noir")
    box_white.active = True   # focus initial

    btn = Button(cx - 100, H // 2 + 130, 200, 46, f_btn, "  ♟  Jouer  ")

    FPS = 60
    run = True
    while run:
        dt = clock.tick(FPS)

        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit

            # Tab pour passer d'un champ à l'autre
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_TAB:
                    box_white.active, box_black.active = (
                        box_black.active, box_white.active)
                if event.key == pygame.K_RETURN:
                    return box_white.get_value(), box_black.get_value()

            box_white.handle_event(event)
            box_black.handle_event(event)
            if btn.handle_event(event):
                return box_white.get_value(), box_black.get_value()

        box_white.update(dt)
        box_black.update(dt)

        # ── Dessin ──────────────────────────────────────────────────────
        win.fill(BORDER_OUTER)
        _draw_checkerboard_bg(win, W, H)

        # Vignette centrale
        vw, vh = 480, 360
        vx, vy = cx - vw // 2, H // 2 - vh // 2 - 20
        vignette = pygame.Surface((vw, vh), pygame.SRCALPHA)
        pygame.draw.rect(vignette, (12, 6, 2, 220), (0, 0, vw, vh), border_radius=18)
        pygame.draw.rect(vignette, (140, 90, 25, 200), (0, 0, vw, vh), width=2, border_radius=18)
        pygame.draw.rect(vignette, (70, 44, 10, 120),  (5, 5, vw-10, vh-10), width=1, border_radius=14)
        win.blit(vignette, (vx, vy))

        # Titre
        title = f_title.render("Échecs", True, COLOR_GOLD)
        win.blit(title, title.get_rect(center=(cx, vy + 55)))

        # Séparateur
        pygame.draw.line(win, (120, 80, 20),
                         (cx - 140, vy + 88), (cx + 140, vy + 88), 1)

        # Icônes de pièces décoratives
        icon_l = f_title.render("♔", True, (200, 160, 50, 180))
        icon_r = f_title.render("♚", True, (60, 40, 10))
        win.blit(icon_l, icon_l.get_rect(center=(cx - 160, vy + 55)))
        win.blit(icon_r, icon_r.get_rect(center=(cx + 160, vy + 55)))

        # Label Blanc
        lbl_w = f_label.render("♔  Joueur Blanc", True, (210, 180, 100))
        win.blit(lbl_w, lbl_w.get_rect(
            midleft=(cx - box_w // 2, H // 2 - 68)))

        # Label Noir
        lbl_b = f_label.render("♚  Joueur Noir", True, (140, 100, 40))
        win.blit(lbl_b, lbl_b.get_rect(
            midleft=(cx - box_w // 2, H // 2 + 22)))

        box_white.draw(win)
        box_black.draw(win)
        btn.draw(win)

        # Astuce TAB
        hint = f_sub.render("TAB pour naviguer  ·  ENTRÉE pour valider", True, (80, 58, 25))
        win.blit(hint, hint.get_rect(center=(cx, H // 2 + 198)))

        display.present()

    return "Blanc", "Noir"


# ══════════════════════════════════════════════════════════════════════════════
#  Utilitaires
# ══════════════════════════════════════════════════════════════════════════════

def get_board_position(x, y, square, border):
    from constants import BOARD_OFFSET_X
    bx = x - border - BOARD_OFFSET_X
    by = y - border
    if bx < 0 or by < 0:
        return None, None
    row = by // square
    col = bx // square
    if 0 <= row < 8 and 0 <= col < 8:
        return row, col
    return None, None


# ══════════════════════════════════════════════════════════════════════════════
#  Boucle principale
# ══════════════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════════════
#  Écran de sélection du mode de jeu
# ══════════════════════════════════════════════════════════════════════════════

class ModeButton:
    """Bouton de mode avec icône et description."""
    def __init__(self, x, y, w, h, font, font_sub, icon, label, desc):
        self.rect     = pygame.Rect(x, y, w, h)
        self.font     = font
        self.font_sub = font_sub
        self.icon     = icon
        self.label    = label
        self.desc     = desc
        self._hover   = False

    def handle_event(self, event):
        if event.type == pygame.MOUSEMOTION:
            self._hover = self.rect.collidepoint(event.pos)
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rect.collidepoint(event.pos):
                return True
        return False

    def draw(self, win):
        bg     = (50, 32, 10) if self._hover else (25, 14, 4)
        border = (220, 170, 60) if self._hover else (100, 65, 20)
        glow   = (255, 200, 60, 40) if self._hover else (0, 0, 0, 0)

        pygame.draw.rect(win, bg, self.rect, border_radius=14)
        pygame.draw.rect(win, border, self.rect, 2, border_radius=14)

        if self._hover:
            glow_surf = pygame.Surface((self.rect.w, self.rect.h), pygame.SRCALPHA)
            glow_surf.fill(glow)
            win.blit(glow_surf, self.rect.topleft)

        cx = self.rect.centerx
        # Icône
        if self.icon == "STAR":      # étoile dessinée (évite les polices sans glyphe)
            adventure._draw_star(win, cx, self.rect.y + 52, 22, True)
        else:
            icon_surf = self.font.render(self.icon, True,
                                         COLOR_GOLD if self._hover else (180, 140, 50))
            win.blit(icon_surf, icon_surf.get_rect(center=(cx, self.rect.y + 52)))
        # Label
        lbl = self.font.render(self.label, True,
                               COLOR_GOLD if self._hover else (200, 160, 70))
        win.blit(lbl, lbl.get_rect(center=(cx, self.rect.y + 100)))
        # Description
        desc = self.font_sub.render(self.desc, True, (130, 100, 45))
        win.blit(desc, desc.get_rect(center=(cx, self.rect.y + 128)))


def mode_selection_screen(win, clock):
    """
    Affiche l'écran de sélection du mode.
    Retourne ("adventure", None), ("pvp", None), ("ai", None) ou ("online", None).
    """
    W, H = win.get_size()

    pygame.font.init()
    def make_font(size, bold=False):
        for name in ("Palatino Linotype", "Georgia", None):
            try:
                return pygame.font.SysFont(name, size, bold=bold)
            except Exception:
                logger.debug("police indisponible : essai suivant", exc_info=True)

    f_title = make_font(48, bold=True)
    f_mode  = make_font(22, bold=True)
    f_sub   = make_font(14)
    f_hint  = make_font(13)

    cx = W // 2
    btn_w, btn_h = 150, 160
    gap = 14
    total_w = btn_w * 4 + gap * 3
    start_x = cx - total_w // 2

    base_y = H // 2 - btn_h // 2 + 30

    btn_adv = ModeButton(
        start_x, base_y, btn_w, btn_h, f_mode, f_sub,
        "STAR", "Aventure", "640 niveaux"
    )
    btn_pvp = ModeButton(
        start_x + (btn_w + gap), base_y, btn_w, btn_h, f_mode, f_sub,
        "\u265f\u265f", "Multijoueur", "2 joueurs"
    )
    btn_ai = ModeButton(
        start_x + (btn_w + gap) * 2, base_y, btn_w, btn_h, f_mode, f_sub,
        "\u265f\u2699", "Contre l'IA", "Libre"
    )
    btn_online = ModeButton(
        start_x + (btn_w + gap) * 3, base_y, btn_w, btn_h, f_mode, f_sub,
        "\U0001F310", "En ligne", "Salons · Tournois"
    )

    FPS = 60
    while True:
        dt = clock.tick(FPS)
        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            if btn_adv.handle_event(event):
                return "adventure", None
            if btn_pvp.handle_event(event):
                return "pvp", None
            if btn_ai.handle_event(event):
                return "ai", None
            if btn_online.handle_event(event):
                return "online", None

        # Draw
        win.fill(BORDER_OUTER)
        _draw_checkerboard_bg(win, W, H)

        vw, vh = 700, 320
        vx, vy = cx - vw // 2, H // 2 - vh // 2 - 10
        panel = pygame.Surface((vw, vh), pygame.SRCALPHA)
        pygame.draw.rect(panel, (12, 6, 2, 225), (0, 0, vw, vh), border_radius=20)
        pygame.draw.rect(panel, (140, 90, 25, 200), (0, 0, vw, vh), width=2, border_radius=20)
        pygame.draw.rect(panel, (70, 44, 10, 100), (5, 5, vw - 10, vh - 10), width=1, border_radius=16)
        win.blit(panel, (vx, vy))

        title = f_title.render("Choisir le mode", True, COLOR_GOLD)
        win.blit(title, title.get_rect(center=(cx, vy + 46)))
        pygame.draw.line(win, (120, 80, 20), (cx - 200, vy + 74), (cx + 200, vy + 74), 1)

        btn_adv.draw(win)
        btn_pvp.draw(win)
        btn_ai.draw(win)
        btn_online.draw(win)

        hint = f_hint.render("Cliquer sur un mode pour continuer", True, (80, 58, 25))
        win.blit(hint, hint.get_rect(center=(cx, vy + vh - 18)))

        display.present()


def color_selection_screen(win, clock):
    """
    Demande au joueur humain quelle couleur il veut jouer contre l'IA.
    Retourne WHITE ou BLACK.
    """
    W, H = win.get_size()

    pygame.font.init()
    def make_font(size, bold=False):
        for name in ("Palatino Linotype", "Georgia", None):
            try:
                return pygame.font.SysFont(name, size, bold=bold)
            except Exception:
                logger.debug("police indisponible : essai suivant", exc_info=True)

    f_title = make_font(40, bold=True)
    f_mode  = make_font(26, bold=True)
    f_sub   = make_font(15)
    f_hint  = make_font(13)

    cx = W // 2
    btn_w, btn_h = 190, 155
    gap = 40

    btn_white = ModeButton(
        cx - btn_w - gap // 2, H // 2 - btn_h // 2 + 30,
        btn_w, btn_h, f_mode, f_sub,
        "♔", "Blancs", "Vous jouez en premier"
    )
    btn_black = ModeButton(
        cx + gap // 2, H // 2 - btn_h // 2 + 30,
        btn_w, btn_h, f_mode, f_sub,
        "♚", "Noirs", "L'IA joue en premier"
    )

    FPS = 60
    while True:
        clock.tick(FPS)
        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            if btn_white.handle_event(event):
                return WHITE
            if btn_black.handle_event(event):
                return BLACK

        win.fill(BORDER_OUTER)
        _draw_checkerboard_bg(win, W, H)

        vw, vh = 480, 310
        vx, vy = cx - vw // 2, H // 2 - vh // 2 - 10
        panel = pygame.Surface((vw, vh), pygame.SRCALPHA)
        pygame.draw.rect(panel, (12, 6, 2, 225), (0, 0, vw, vh), border_radius=20)
        pygame.draw.rect(panel, (140, 90, 25, 200), (0, 0, vw, vh), width=2, border_radius=20)
        win.blit(panel, (vx, vy))

        title = f_title.render("Choisir votre couleur", True, COLOR_GOLD)
        win.blit(title, title.get_rect(center=(cx, vy + 44)))
        pygame.draw.line(win, (120, 80, 20), (cx - 150, vy + 68), (cx + 150, vy + 68), 1)

        btn_white.draw(win)
        btn_black.draw(win)

        hint = f_hint.render("Cliquer sur votre couleur", True, (80, 58, 25))
        win.blit(hint, hint.get_rect(center=(cx, vy + vh - 18)))

        display.present()


def time_control_screen(win, clock):
    """Choix de la cadence (pendule) pour une partie locale ou contre l'IA.
    Retourne (secondes par camp, incrément par coup) ; (None, 0) = sans limite."""
    W, H = win.get_size()

    pygame.font.init()
    def make_font(size, bold=False):
        for name in ("Palatino Linotype", "Georgia", None):
            try:
                return pygame.font.SysFont(name, size, bold=bold)
            except Exception:
                logger.debug("police indisponible : essai suivant", exc_info=True)

    f_title = make_font(40, bold=True)
    f_mode  = make_font(22, bold=True)
    f_sub   = make_font(14)
    f_hint  = make_font(13)

    options = [
        ("\u221e", "Sans limite", "Pas de pendule", (None, 0)),
        ("\u26a1", "Blitz", "5 min + 3 s", (300, 3)),
        ("\u23f1", "Rapide", "10 min", (600, 0)),
        ("\u265c", "Classique", "30 min", (1800, 0)),
    ]
    cx = W // 2
    btn_w, btn_h, gap = 150, 150, 14
    total = len(options) * btn_w + (len(options) - 1) * gap
    x0 = cx - total // 2
    buttons = [ModeButton(x0 + i * (btn_w + gap), H // 2 - btn_h // 2 + 30, btn_w, btn_h,
                          f_mode, f_sub, icon, label, desc)
               for i, (icon, label, desc, _) in enumerate(options)]

    while True:
        clock.tick(60)
        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            for btn, opt in zip(buttons, options):
                if btn.handle_event(event):
                    return opt[3]

        win.fill(BORDER_OUTER)
        _draw_checkerboard_bg(win, W, H)
        vw, vh = total + 60, 310
        vx, vy = cx - vw // 2, H // 2 - vh // 2 - 10
        panel = pygame.Surface((vw, vh), pygame.SRCALPHA)
        pygame.draw.rect(panel, (12, 6, 2, 225), (0, 0, vw, vh), border_radius=20)
        pygame.draw.rect(panel, (140, 90, 25, 200), (0, 0, vw, vh), width=2, border_radius=20)
        win.blit(panel, (vx, vy))
        title = f_title.render("Cadence de jeu", True, COLOR_GOLD)
        win.blit(title, title.get_rect(center=(cx, vy + 44)))
        pygame.draw.line(win, (120, 80, 20), (cx - 150, vy + 68), (cx + 150, vy + 68), 1)
        for btn in buttons:
            btn.draw(win)
        hint = f_hint.render("Le temps écoulé = défaite", True, (80, 58, 25))
        win.blit(hint, hint.get_rect(center=(cx, vy + vh - 18)))
        display.present()


def difficulty_selection_screen(win, clock):
    """
    Écran de sélection du niveau de difficulté de l'IA.
    Retourne la profondeur de l'IA : 1 (Facile), 3 (Moyen), 4 (Difficile), 5 (Expert).
    """
    W, H = win.get_size()

    pygame.font.init()
    def make_font(size, bold=False):
        for name in ("Palatino Linotype", "Georgia", None):
            try:
                return pygame.font.SysFont(name, size, bold=bold)
            except Exception:
                logger.debug("police indisponible : essai suivant", exc_info=True)

    f_title = make_font(40, bold=True)
    f_mode  = make_font(22, bold=True)
    f_sub   = make_font(14)
    f_hint  = make_font(13)

    cx = W // 2

    btn_w, btn_h = 140, 165
    gap  = 16
    total_w = btn_w * 4 + gap * 3
    start_x = cx - total_w // 2
    base_y  = H // 2 - btn_h // 2 + 30

    LEVELS = [
        ("★☆☆☆", "Facile",    "Pour débuter",          1, (70, 180, 80)),
        ("★★☆☆", "Moyen",     "Un vrai défi tactique", 3, (210, 155, 40)),
        ("★★★☆", "Difficile", "Calcule en profondeur", 4, (190, 55, 55)),
        ("★★★★", "Expert",    "Sans pitié", 5, (140, 60, 190)),
    ]

    class DiffButton:
        def __init__(self, x, y, w, h, icon, label, desc, value, accent):
            self.rect   = pygame.Rect(x, y, w, h)
            self.icon   = icon
            self.label  = label
            self.desc   = desc
            self.value  = value
            self.accent = accent
            self._hover = False

        def handle_event(self, event):
            if event.type == pygame.MOUSEMOTION:
                self._hover = self.rect.collidepoint(event.pos)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if self.rect.collidepoint(event.pos):
                    return True
            return False

        def draw(self, win):
            ac  = self.accent
            bg  = (ac[0]//6, ac[1]//6, ac[2]//6) if not self._hover else (ac[0]//4, ac[1]//4, ac[2]//4)
            bd  = ac if self._hover else tuple(c // 2 for c in ac)

            pygame.draw.rect(win, bg, self.rect, border_radius=14)
            pygame.draw.rect(win, bd, self.rect, 2, border_radius=14)

            if self._hover:
                glow = pygame.Surface((self.rect.w, self.rect.h), pygame.SRCALPHA)
                glow.fill((*ac, 30))
                win.blit(glow, self.rect.topleft)

            ccx = self.rect.centerx
            icon_s = f_mode.render(self.icon, True, ac if self._hover else tuple(c * 2 // 3 for c in ac))
            win.blit(icon_s, icon_s.get_rect(center=(ccx, self.rect.y + 46)))

            lbl_s = f_mode.render(self.label, True, COLOR_GOLD if self._hover else (170, 130, 50))
            win.blit(lbl_s, lbl_s.get_rect(center=(ccx, self.rect.y + 90)))

            desc_s = f_sub.render(self.desc, True, (130, 100, 45) if self._hover else (80, 60, 25))
            # Wrap si trop long
            win.blit(desc_s, desc_s.get_rect(center=(ccx, self.rect.y + 118)))

    buttons = [
        DiffButton(start_x + i * (btn_w + gap), base_y, btn_w, btn_h,
                   icon, label, desc, val, ac)
        for i, (icon, label, desc, val, ac) in enumerate(LEVELS)
    ]

    FPS = 60
    while True:
        clock.tick(FPS)
        for event in display.get_events():
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            for btn in buttons:
                if btn.handle_event(event):
                    return btn.value

        win.fill(BORDER_OUTER)
        _draw_checkerboard_bg(win, W, H)

        vw, vh = 680, 320
        vx, vy = cx - vw // 2, H // 2 - vh // 2 - 10
        panel = pygame.Surface((vw, vh), pygame.SRCALPHA)
        pygame.draw.rect(panel, (12, 6, 2, 225), (0, 0, vw, vh), border_radius=20)
        pygame.draw.rect(panel, (140, 90, 25, 200), (0, 0, vw, vh), width=2, border_radius=20)
        pygame.draw.rect(panel, (70, 44, 10, 100), (5, 5, vw - 10, vh - 10), width=1, border_radius=16)
        win.blit(panel, (vx, vy))

        title = f_title.render("Niveau de difficulté", True, COLOR_GOLD)
        win.blit(title, title.get_rect(center=(cx, vy + 44)))
        pygame.draw.line(win, (120, 80, 20), (cx - 170, vy + 72), (cx + 170, vy + 72), 1)

        for btn in buttons:
            btn.draw(win)

        hint = f_hint.render("Cliquer sur un niveau pour continuer", True, (80, 58, 25))
        win.blit(hint, hint.get_rect(center=(cx, vy + vh - 18)))

        display.present()


def main():
    logging.basicConfig(level=os.environ.get("CHESS_LOG", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    pygame.init()
    win   = display.init(Width, Height, "Échecs")   # fenêtre adaptative
    clock = pygame.time.Clock()
    FPS   = 60

    images = load_assets()

    def start_new_game(net=None):
        """
        Lance le flux complet de sélection et retourne un objet Game prêt.
        net : NetworkClient déjà connecté (retour d'une partie en ligne) -> on revient
              directement au salon / tournoi au lieu du choix du mode.
        """
        from constants import WHITE, BLACK
        import online

        # 1. Choix du mode
        if net is None:
            mode, _ = mode_selection_screen(win, clock)
        else:
            mode = "online"

        if mode == "adventure":
            adventure.run(win, clock, images)
            return start_new_game()

        ai_color    = None
        human_color = None
        ai_depth    = 2
        network     = None
        my_color    = None

        if mode == "ai":
            human_color = color_selection_screen(win, clock)
            ai_color    = BLACK if human_color == WHITE else WHITE
            ai_depth    = difficulty_selection_screen(win, clock)

        elif mode == "online":
            if net is None or not net.connected:
                net = online.connection_screen(win, clock)
                if net is None:
                    return start_new_game()          # retour au menu principal
            result = online.run(win, clock, net)     # salon : parties à 2, tournois…
            if result == "lost":
                net.disconnect()
                return start_new_game()
            if result != "game":                     # "back" : le joueur quitte le salon
                return start_new_game()
            network  = net
            my_color = WHITE if net.color == "white" else BLACK

        # 4. Saisie des noms (en mode réseau, on pré-remplit avec le pseudo)
        if mode == "online":
            # Récupérer les noms depuis l'objet network (pseudo local + adversaire)
            if my_color == WHITE:
                name_white = network.my_name
                name_black = network.opponent
            else:
                name_white = network.opponent
                name_black = network.my_name
        else:
            name_white, name_black = name_entry_screen(win, clock)

        # Remplacer le nom de l'IA si nécessaire
        if ai_color == WHITE:
            name_white = "IA ⚙"
        elif ai_color == BLACK:
            name_black = "IA ⚙"

        # 5. Cadence (pendule) : parties locales et contre l'IA ; en ligne, c'est le serveur qui juge
        clock_cfg = (None, 0) if mode == "online" else time_control_screen(win, clock)

        lw, lh = display.get_logical()   # plus large que Width sur Android
        new_game = Game(lw, lh, Rows, Cols, Square, win, images,
                        name_white=name_white, name_black=name_black,
                        ai_color=ai_color, ai_depth=ai_depth,
                        network=network, my_color=my_color)
        new_game.set_clock(*clock_cfg)
        return new_game

    def next_game(old_game):
        """Après une partie terminée : retour au salon en ligne, ou au menu principal."""
        net = old_game.network
        if net is not None and net.lobby and net.connected:
            return start_new_game(net)
        if net is not None:
            net.disconnect()
        return start_new_game()

    game = start_new_game()

    # Aide (mode « Contre l'IA ») : après HELP_DELAY_MS sans coup du joueur, on surligne le meilleur coup
    help_len, help_t0, help_game = 0, pygame.time.get_ticks(), game

    run = True
    while run:
        clock.tick(FPS)

        if game.ai_color is not None and game.network is None:
            now = pygame.time.get_ticks()
            human = BLACK if game.ai_color == WHITE else WHITE
            if len(game._history) != help_len or game is not help_game:   # coup joué / annulé / nouvelle partie
                help_len, help_t0, help_game = len(game._history), now, game
                game.hint_move = None
            if (game.turn == human and game.status in ("playing", "check")
                    and not game._promotion_pending):
                if now - help_t0 >= adventure.HELP_DELAY_MS and not game.hint_move:
                    game.hint_move = adventure.hint_step(game, human)
                    if game.hint_move:
                        game.hint_text = "AIDE : jouez %s - %s" % (
                            adventure._sq_name(*game.hint_move[:2]), adventure._sq_name(*game.hint_move[2:]))
            else:
                help_t0 = now
                game.hint_move = None

        # Coup de l'IA si c'est son tour
        if (game.ai_color is not None
                and game.turn == game.ai_color
                and game.status in ("playing", "check")):
            game.ai_step()      # calcul en arrière-plan : la boucle (affichage, clics) continue

        # Traitement des messages réseau
        if game.network is not None:
            for msg in game.network.poll_all():
                game.handle_network_message(msg)
            game.report_result_if_over()

        game.clock_tick()          # pendule (sans effet si aucune cadence choisie)
        game.update_window()

        for event in display.get_events():
            if event.type == pygame.QUIT:
                run = False

            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_SPACE:
                    # ESPACE ne relance que si la partie est terminée
                    if game.status in ("checkmate", "stalemate", "kings_draw", "resign"):
                        game = next_game(game)
                elif event.key == pygame.K_ESCAPE and game.reviewing:
                    game.review_exit()
                elif event.key == pygame.K_LEFT:
                    game.review_step(-1)
                elif event.key == pygame.K_RIGHT:
                    game.review_step(+1)
                elif event.key == pygame.K_HOME:
                    game.review_goto(0)
                elif event.key == pygame.K_c and (pygame.key.get_mods() & pygame.KMOD_CTRL):
                    game.copy_fen()                       # Ctrl+C : position FEN → presse-papiers
                elif event.key == pygame.K_v and (pygame.key.get_mods() & pygame.KMOD_CTRL):
                    game.paste_fen()                      # Ctrl+V : charger une position FEN
                elif event.key == pygame.K_s and (pygame.key.get_mods() & pygame.KMOD_CTRL):
                    game.save_pgn()                       # Ctrl+S : enregistrer la partie (PGN)
                # Ctrl+Z → annuler le dernier coup
                elif event.key == pygame.K_z and (pygame.key.get_mods() & pygame.KMOD_CTRL):
                    if (game.status not in ("checkmate", "stalemate", "kings_draw", "resign")
                            and game.network is None
                            and not game._promotion_pending):
                        game.undo_last_move()
                        game._update_status()

            elif event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    x, y = display.mouse_pos()
                    # Android : pas de touche ESPACE, un toucher relance la partie terminée
                    if (display.IS_ANDROID and game.status in
                            ("checkmate", "stalemate", "kings_draw", "resign")):
                        game = next_game(game)
                        continue
                    # Si une promotion est en attente, router vers le menu de promotion
                    if game._promotion_pending:
                        game.handle_promotion_click(x, y)
                    else:
                        row, col = get_board_position(x, y, Square, BORDER)
                        if row is not None:
                            game.handle_click(row, col)
                            if game.status == "playing":
                                game._update_status()
                        else:
                            # Clic en dehors du plateau → vérifier le panneau latéral
                            game.handle_panel_click(x, y)

    pygame.quit()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()      # exécutable gelé (PyInstaller) + recherche multi-cœurs
    main()