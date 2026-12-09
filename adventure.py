# -*- coding: utf-8 -*-
"""
Mode Aventure : carte de niveaux, étoiles, pièces d'or, sauvegarde.

Points d'entrée : run(win, clock, images)
Les niveaux sont décrits dans levels.py.
"""
import json
import math
import os

import pygame

import display
from constants import (
    WHITE, BLACK, Rows, Cols, Square, BORDER, BOARD_SIZE, COMPACT,
    BORDER_OUTER, LIGHT_SQUARE, DARK_SQUARE, COLOR_GOLD,
)
from game import Game
from levels import LEVELS, WORLDS, LEVELS_VERSION
from Pieces import Pawn, Rook, Knight, Bishop, Queen, King
import logging
logger = logging.getLogger(__name__)


END_STATES = ("checkmate", "stalemate", "kings_draw", "resign")

# Aide au joueur : après HELP_DELAY_MS sans coup joué, le meilleur coup est mis en surbrillance.
HELP_DELAY_MS = 60_000
HELP_DEPTH = 5            # profondeur de recherche du conseiller
HELP_MAX_SECONDS = 4.0    # plafond de calcul du conseil

# Pour tester : définir la variable d'environnement ECHECS_DEBUG_UNLOCK=1 débloque tous les niveaux
UNLOCK_ALL = os.environ.get("ECHECS_DEBUG_UNLOCK") == "1"

# ══════════════════════════════════════════════════════════════════════
#  Sauvegarde de la progression
# ══════════════════════════════════════════════════════════════════════

def _progress_path():
    # Android : dossier privé de l'application (aucune permission requise)
    base = os.environ.get("ANDROID_PRIVATE") or os.environ.get("ANDROID_APP_PATH")
    if not base:
        base = os.path.expanduser("~")
    return os.path.join(base, "echecs_aventure.json")


class Progress:
    def __init__(self):
        self.stars = {}     # index de niveau -> meilleur nombre d'étoiles (1 à 3)
        self.gold = 0

    @classmethod
    def load(cls):
        p = cls()
        try:
            with open(_progress_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            p.gold = max(0, int(data.get("gold", 0)))
            # Les étoiles d'une ancienne version (autre liste de niveaux) ne correspondent plus
            if int(data.get("levels_version", 1)) == LEVELS_VERSION:
                p.stars = {int(k): max(0, min(3, int(v))) for k, v in data.get("stars", {}).items()}
        except Exception:
            logger.warning("sauvegarde de progression illisible : on repart de zéro", exc_info=True)
        return p

    def save(self):
        try:
            with open(_progress_path(), "w", encoding="utf-8") as f:
                json.dump({"stars": {str(k): v for k, v in self.stars.items()},
                           "gold": self.gold, "levels_version": LEVELS_VERSION}, f)
        except Exception:
            logger.warning("sauvegarde de progression impossible", exc_info=True)

    def unlocked(self, idx):
        if UNLOCK_ALL:
            return True
        return idx == 0 or self.stars.get(idx - 1, 0) >= 1

    def total_stars(self):
        return sum(self.stars.values())

    def record(self, idx, stars):
        """Enregistre une victoire. Retourne (or_gagné, record_battu)."""
        old = self.stars.get(idx, 0)
        new = max(old, stars)
        gain = 10 * (new - old) + (20 if old == 0 else 0)
        self.stars[idx] = new
        self.gold += gain
        self.save()
        return gain, new > old


# ══════════════════════════════════════════════════════════════════════
#  Textes
# ══════════════════════════════════════════════════════════════════════

def objective_text(lv):
    t = lv["type"]
    if t == "mate":
        n = lv["mate_in"]
        return "Mat en %d coup%s" % (n, "s" if n > 1 else "")
    if t == "capture":
        return "Capturez %d pièces en %d coups" % (lv["target"], lv["limit"])
    if t == "duel":
        return "Mat en %d coups maximum" % lv["limit"]
    return "Gagnez en %d coups maximum" % lv["limit"]


def badge_text(lv):
    t = lv["type"]
    if t == "mate":
        return "Mat en %d" % lv["mate_in"]
    return {"capture": "Butin", "duel": "Duel", "win": "Victoire", "boss": "BOSS"}[t]


_DEPTH_LABEL = {1: "facile", 2: "moyenne", 3: "difficile", 4: "très difficile", 5: "experte"}


def stars_text(n):
    """Étoiles en texte pour les messages : « 2 étoiles »."""
    return "%d étoile%s" % (n, "s" if n > 1 else "")


def world_of(idx):
    name = WORLDS[0][1]
    num = 1
    for i, (start, title) in enumerate(WORLDS):
        if idx >= start:
            name, num = title, i + 1
    return num, name


# ══════════════════════════════════════════════════════════════════════
#  Outils de dessin
# ══════════════════════════════════════════════════════════════════════

_fonts = {}


def _font(size, bold=False):
    key = (size, bold)
    if key not in _fonts:
        f = None
        for name in ("Palatino Linotype", "Georgia", None):
            try:
                f = pygame.font.SysFont(name, size, bold=bold)
                break
            except Exception:
                logger.debug("police indisponible : essai suivant", exc_info=True)
        _fonts[key] = f
    return _fonts[key]


def _wrap(font, text, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if font.size(t)[0] <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _draw_background(win):
    W, H = win.get_size()
    win.fill(BORDER_OUTER)
    sq = 60
    for r in range(H // sq + 1):
        for c in range(W // sq + 1):
            col = LIGHT_SQUARE if (r + c) % 2 == 0 else DARK_SQUARE
            dim = tuple(max(0, v - 160) for v in col)
            pygame.draw.rect(win, dim, (c * sq, r * sq, sq, sq))


def _star_points(cx, cy, r):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def _draw_star(win, cx, cy, r, filled):
    pts = _star_points(cx, cy, r)
    if filled:
        pygame.draw.polygon(win, (255, 205, 60), pts)
        pygame.draw.polygon(win, (150, 100, 10), pts, 2)
    else:
        pygame.draw.polygon(win, (40, 28, 12), pts)
        pygame.draw.polygon(win, (90, 65, 25), pts, 2)


def _draw_stars_row(win, cx, cy, r, count, total=3):
    gap = int(r * 2.3)
    x0 = cx - gap * (total - 1) // 2
    for i in range(total):
        _draw_star(win, x0 + i * gap, cy, r, i < count)


def _draw_coin(win, cx, cy, r):
    pygame.draw.circle(win, (255, 205, 60), (cx, cy), r)
    pygame.draw.circle(win, (150, 100, 10), (cx, cy), r, 2)
    pygame.draw.circle(win, (210, 150, 20), (cx, cy), int(r * 0.6), 2)


def _draw_button(win, rect, label, hover, primary=True, font=None):
    font = font or _font(24, True)
    if primary:
        bg = (120, 78, 14) if hover else (90, 58, 10)
        bd = (255, 210, 80) if hover else (200, 150, 40)
        tx = (255, 235, 170)
    else:
        bg = (50, 32, 10) if hover else (30, 18, 6)
        bd = (200, 150, 50) if hover else (110, 72, 18)
        tx = (220, 180, 90) if hover else (170, 125, 40)
    pygame.draw.rect(win, bg, rect, border_radius=12)
    pygame.draw.rect(win, bd, rect, 2, border_radius=12)
    s = font.render(label, True, tx)
    win.blit(s, s.get_rect(center=rect.center))


def _draw_panel(win, rect):
    panel = pygame.Surface(rect.size, pygame.SRCALPHA)
    pygame.draw.rect(panel, (12, 6, 2, 235), (0, 0, rect.w, rect.h), border_radius=20)
    pygame.draw.rect(panel, (140, 90, 25, 220), (0, 0, rect.w, rect.h), width=2, border_radius=20)
    pygame.draw.rect(panel, (70, 44, 10, 120), (6, 6, rect.w - 12, rect.h - 12), width=1, border_radius=16)
    win.blit(panel, rect.topleft)


def _quit_all():
    pygame.quit()
    raise SystemExit


def _back_pressed(event):
    if event.type != pygame.KEYDOWN:
        return False
    keys = [pygame.K_ESCAPE]
    if hasattr(pygame, "K_AC_BACK"):
        keys.append(pygame.K_AC_BACK)
    return event.key in keys


# ══════════════════════════════════════════════════════════════════════
#  Carte des niveaux
# ══════════════════════════════════════════════════════════════════════

LEVELS_PER_WORLD = 20
MAP_COLS = 5
MAP_ROW_H = 118          # écart vertical entre deux rangées de niveaux
MAP_HEADER_H = 96        # bandeau de titre de chaque monde
MAP_TOP = 150            # zone réservée au titre (fixe) en haut de l'écran


def _node_positions(W, n, cols=MAP_COLS):
    """Position (x, y) de chaque niveau dans le repère de la carte défilante.
    Le chemin serpente : une rangée vers la droite, la suivante vers la gauche."""
    content_w = min(W - 220, 1100)
    x0 = W // 2 - content_w // 2
    dx = content_w / (cols - 1)
    rows_per_world = LEVELS_PER_WORLD // cols
    world_h = MAP_HEADER_H + rows_per_world * MAP_ROW_H
    pts = []
    for i in range(n):
        w, k = divmod(i, LEVELS_PER_WORLD)
        r, c = divmod(k, cols)
        if r % 2 == 1:
            c = cols - 1 - c
        pts.append((int(x0 + c * dx),
                    int(w * world_h + MAP_HEADER_H + r * MAP_ROW_H + MAP_ROW_H // 2)))
    return pts, world_h


def _scroll_to(pts, idx, view_h, total_h):
    """Défilement qui place le niveau idx au centre de la zone visible."""
    off = pts[idx][1] - (MAP_TOP + (view_h - MAP_TOP) // 2)
    return max(0, min(off, max(0, total_h - view_h)))


def map_screen(win, clock, progress, focus=None):
    """Affiche la carte (défilante). Retourne l'index du niveau choisi, ou None pour le menu."""
    W, H = win.get_size()
    pts, world_h = _node_positions(W, len(LEVELS))
    n_worlds = (len(LEVELS) + LEVELS_PER_WORLD - 1) // LEVELS_PER_WORLD
    total_h = n_worlds * world_h + 60
    back_rect = pygame.Rect(24, 24, 150, 52)
    cur_rect = pygame.Rect(W - 190, H - 76, 166, 52)
    f_title = _font(46, True)
    f_num = _font(26, True)
    f_small = _font(15)
    f_gold = _font(26, True)
    f_world = _font(30, True)
    t = 0

    # Niveau « en cours » : le premier non réussi et débloqué
    current = next((i for i in range(len(LEVELS)) if progress.stars.get(i, 0) == 0
                    and progress.unlocked(i)), len(LEVELS) - 1)
    off = float(_scroll_to(pts, current if focus is None else focus, H, total_h))
    max_off = max(0, total_h - H)

    press = None            # (position de départ, décalage de départ) pendant un glissement
    dragged = False
    vel = 0.0

    def node_at(pos):
        for i, (x, y) in enumerate(pts):
            ys = y - off
            if ys < MAP_TOP - 50 or ys > H + 50:
                continue
            rad = 46 if LEVELS[i]["type"] == "boss" else 40
            if (pos[0] - x) ** 2 + (pos[1] - ys) ** 2 <= (rad + 10) ** 2:
                return i
        return None

    while True:
        dt = clock.tick(60)
        t += dt
        mx, my = display.mouse_pos()
        for event in display.get_events():
            if event.type == pygame.QUIT:
                _quit_all()
            if _back_pressed(event):
                return None
            if event.type == pygame.KEYDOWN:
                step = {pygame.K_UP: -MAP_ROW_H, pygame.K_DOWN: MAP_ROW_H,
                        pygame.K_PAGEUP: -H * 0.8, pygame.K_PAGEDOWN: H * 0.8,
                        pygame.K_HOME: -1e9, pygame.K_END: 1e9}.get(event.key)
                if step is not None:
                    off = max(0, min(max_off, off + step))
                    vel = 0
            elif event.type == pygame.MOUSEWHEEL:
                off = max(0, min(max_off, off - event.y * 90))
                vel = 0
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if back_rect.collidepoint(event.pos):
                    return None
                if cur_rect.collidepoint(event.pos):
                    off = float(_scroll_to(pts, current, H, total_h))
                    vel = 0
                    continue
                press = (event.pos, off)
                dragged = False
                vel = 0
            elif event.type == pygame.MOUSEMOTION and press is not None:
                dy = event.pos[1] - press[0][1]
                if abs(dy) > 10 or abs(event.pos[0] - press[0][0]) > 10:
                    dragged = True
                if dragged:
                    new = max(0, min(max_off, press[1] - dy))
                    vel = new - off
                    off = new
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                if press is not None and not dragged:
                    i = node_at(event.pos)
                    if i is not None and event.pos[1] > MAP_TOP - 20 and progress.unlocked(i):
                        return i
                press = None
        # inertie après un glissement
        if press is None and abs(vel) > 0.5:
            off = max(0, min(max_off, off + vel))
            vel *= 0.92
        else:
            if press is None:
                vel = 0

        _draw_background(win)

        # Chemin
        for i in range(len(pts) - 1):
            y1, y2 = pts[i][1] - off, pts[i + 1][1] - off
            if max(y1, y2) < MAP_TOP - 20 or min(y1, y2) > H + 20:
                continue
            ok = progress.unlocked(i + 1)
            col = (200, 150, 40) if ok else (70, 50, 20)
            p1, p2 = (pts[i][0], int(y1)), (pts[i + 1][0], int(y2))
            pygame.draw.line(win, (20, 10, 2), p1, p2, 14)
            pygame.draw.line(win, col, p1, p2, 8)

        # Bandeaux de monde
        for w in range(n_worlds):
            y = w * world_h + MAP_HEADER_H // 2 - off
            if y < MAP_TOP - 40 or y > H + 40:
                continue
            start = w * LEVELS_PER_WORLD
            _, wname = world_of(start)
            band = pygame.Surface((W, 54), pygame.SRCALPHA)
            band.fill((12, 6, 2, 220))
            win.blit(band, (0, int(y) - 27))
            pygame.draw.line(win, (140, 90, 25), (0, int(y) - 27), (W, int(y) - 27), 2)
            pygame.draw.line(win, (140, 90, 25), (0, int(y) + 27), (W, int(y) + 27), 2)
            done = sum(progress.stars.get(i, 0) for i in range(start, min(start + LEVELS_PER_WORLD, len(LEVELS))))
            s = f_world.render("Monde %d : %s" % (w + 1, wname), True, COLOR_GOLD)
            win.blit(s, s.get_rect(center=(W // 2, int(y) - 2)))
            s2 = f_small.render("%d / %d étoiles" % (done, 3 * LEVELS_PER_WORLD), True, (200, 160, 80))
            win.blit(s2, (W - 30 - s2.get_width(), int(y) - 9))

        # Niveaux
        for i, (x, y0) in enumerate(pts):
            y = int(y0 - off)
            if y < MAP_TOP - 70 or y > H + 70:
                continue
            lv = LEVELS[i]
            boss = lv["type"] == "boss"
            rad = 46 if boss else 40
            unlocked = progress.unlocked(i)
            stars = progress.stars.get(i, 0)

            if i == current:
                pulse = 6 + 4 * math.sin(t / 250.0)
                pygame.draw.circle(win, (255, 220, 100), (x, y), int(rad + pulse), 3)

            if not unlocked:
                fill, edge, txt = (45, 34, 20), (80, 60, 30), (110, 90, 55)
            elif boss:
                fill, edge, txt = (150, 40, 25), (255, 150, 90), (255, 235, 200)
            elif stars:
                fill, edge, txt = (200, 145, 30), (255, 220, 110), (40, 22, 4)
            else:
                fill, edge, txt = (110, 72, 18), (255, 200, 80), (255, 235, 170)
            pygame.draw.circle(win, (10, 5, 1), (x, y + 4), rad)
            pygame.draw.circle(win, fill, (x, y), rad)
            pygame.draw.circle(win, edge, (x, y), rad, 4)

            if unlocked:
                num = f_num.render(str(i + 1), True, txt)
                win.blit(num, num.get_rect(center=(x, y)))
            else:
                # petit cadenas dessiné
                pygame.draw.rect(win, txt, (x - 11, y - 3, 22, 16), border_radius=3)
                pygame.draw.arc(win, txt, (x - 8, y - 15, 16, 20), 0, math.pi, 3)

            if unlocked and stars:
                # niveau réussi : les étoiles obtenues (dorées) remplacent l'étiquette sous le rond
                _draw_stars_row(win, x, y + rad + 16, 11, stars)
                pygame.draw.circle(win, (255, 220, 110), (x, y), rad + 2, 2)
            else:
                lbl = f_small.render(badge_text(lv), True,
                                     (230, 190, 100) if unlocked else (100, 80, 45))
                win.blit(lbl, lbl.get_rect(center=(x, y + rad + 14)))

        # Barre de défilement
        if max_off > 0:
            tr_top, tr_h = MAP_TOP, H - MAP_TOP - 90
            pygame.draw.rect(win, (40, 28, 12), (W - 10, tr_top, 6, tr_h), border_radius=3)
            th = max(30, int(tr_h * H / total_h))
            ty = tr_top + int((tr_h - th) * off / max_off)
            pygame.draw.rect(win, (200, 150, 40), (W - 10, ty, 6, th), border_radius=3)

        # En-tête fixe (par-dessus la carte)
        head = pygame.Surface((W, MAP_TOP - 20), pygame.SRCALPHA)
        head.fill((20, 10, 4, 245))
        win.blit(head, (0, 0))
        pygame.draw.line(win, (140, 90, 25), (0, MAP_TOP - 20), (W, MAP_TOP - 20), 2)
        title = f_title.render("AVENTURE", True, COLOR_GOLD)
        win.blit(title, title.get_rect(center=(W // 2, 56)))
        done_levels = sum(1 for v in progress.stars.values() if v > 0)
        sub = f_small.render("%d / %d étoiles  •  %d / %d niveaux réussis" % (
            progress.total_stars(), 3 * len(LEVELS), done_levels, len(LEVELS)), True, (200, 160, 80))
        win.blit(sub, sub.get_rect(center=(W // 2, 100)))
        hov = back_rect.collidepoint(mx, my)
        _draw_button(win, back_rect, "Menu", hov, primary=False, font=_font(22, True))
        g = f_gold.render(str(progress.gold), True, (255, 220, 120))
        gx = W - 40 - g.get_width()
        win.blit(g, (gx, 36))
        _draw_coin(win, gx - 24, 52, 16)

        # Bouton « niveau actuel »
        _draw_button(win, cur_rect, "Niveau %d" % (current + 1), cur_rect.collidepoint(mx, my),
                     primary=True, font=_font(20, True))

        display.present()


# ══════════════════════════════════════════════════════════════════════
#  Fenêtre de présentation d'un niveau
# ══════════════════════════════════════════════════════════════════════

def level_intro(win, clock, progress, idx):
    """Retourne True pour jouer, False pour revenir à la carte."""
    lv = LEVELS[idx]
    W, H = win.get_size()
    snapshot = win.copy()
    shade = pygame.Surface((W, H), pygame.SRCALPHA)
    shade.fill((0, 0, 0, 150))

    pw, ph = 660, 470
    rect = pygame.Rect(W // 2 - pw // 2, H // 2 - ph // 2, pw, ph)
    btn_play = pygame.Rect(rect.centerx - 230, rect.bottom - 90, 210, 58)
    btn_back = pygame.Rect(rect.centerx + 20, rect.bottom - 90, 210, 58)
    wnum, wname = world_of(idx)

    f_small = _font(17)
    f_text = _font(21)
    f_obj = _font(30, True)
    f_title = _font(36, True)

    while True:
        clock.tick(60)
        mx, my = display.mouse_pos()
        for event in display.get_events():
            if event.type == pygame.QUIT:
                _quit_all()
            if _back_pressed(event):
                return False
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if btn_play.collidepoint(event.pos):
                    return True
                if btn_back.collidepoint(event.pos) or not rect.collidepoint(event.pos):
                    return False
            if event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_SPACE):
                return True

        win.blit(snapshot, (0, 0))
        win.blit(shade, (0, 0))
        _draw_panel(win, rect)

        s = f_small.render("Niveau %d  •  Monde %d : %s" % (idx + 1, wnum, wname), True, (170, 130, 60))
        win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 34)))
        s = f_title.render(lv["title"], True, COLOR_GOLD)
        win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 82)))
        pygame.draw.line(win, (120, 80, 20), (rect.x + 60, rect.y + 112), (rect.right - 60, rect.y + 112), 1)

        s = f_obj.render(objective_text(lv), True, (255, 235, 170))
        win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 156)))

        y = rect.y + 198
        for line in _wrap(f_text, lv["tip"], rect.w - 120):
            s = f_text.render(line, True, (200, 170, 100))
            win.blit(s, s.get_rect(center=(rect.centerx, y)))
            y += 28

        s = f_small.render("Vous jouez les Blancs.  Difficulté de l'IA : %s" %
                           _DEPTH_LABEL.get(lv["depth"], "très difficile"),
                           True, (140, 110, 50))
        win.blit(s, s.get_rect(center=(rect.centerx, rect.bottom - 122)))

        best = progress.stars.get(idx, 0)
        if best:
            lab = f_small.render("Record : %s" % stars_text(best), True, (255, 220, 120))
            win.blit(lab, lab.get_rect(center=(rect.centerx, rect.bottom - 150)))
            _draw_stars_row(win, rect.centerx, rect.bottom - 178, 13, best)
        else:
            lab = f_small.render("Pas encore réussi", True, (140, 110, 50))
            win.blit(lab, lab.get_rect(center=(rect.centerx, rect.bottom - 150)))

        _draw_button(win, btn_play, "Jouer", btn_play.collidepoint(mx, my), True)
        _draw_button(win, btn_back, "Retour", btn_back.collidepoint(mx, my), False)
        display.present()


# ══════════════════════════════════════════════════════════════════════
#  Partie de niveau
# ══════════════════════════════════════════════════════════════════════

_PIECES = {
    "p": (Pawn, "Pawn", "pawn"), "r": (Rook, "Rook", "rook"),
    "n": (Knight, "Knight", "knight"), "b": (Bishop, "Bishop", "bishop"),
    "q": (Queen, "Queen", "queen"), "k": (King, "King", "king"),
}


def load_position(game, placement):
    """Pose une position (champ « placement » d'un FEN) sur le plateau du jeu."""
    grid = [[0] * Cols for _ in range(Rows)]
    for r, rank in enumerate(placement.split("/")):
        c = 0
        for ch in rank:
            if ch.isdigit():
                c += int(ch)
                continue
            color = WHITE if ch.isupper() else BLACK
            cls, tname, iname = _PIECES[ch.lower()]
            img = game.images[("w_" if color == WHITE else "b_") + iname]
            piece = cls(game.square, img, color, tname, r, c)
            if tname in ("King", "Rook"):
                piece.has_moved = True          # pas de roque dans les niveaux préparés
            if tname == "Pawn":
                start = 6 if color == WHITE else 1
                piece.first_move = (r == start)
            grid[r][c] = piece
            c += 1
    game.board.board = grid
    game.turn = WHITE
    game.en_passant_col = None
    game.en_passant_row = None
    game.status = "playing"
    game._history = []
    game._undo_stack = []
    game._move_count = 0
    game.white_pieces_left = sum(1 for row in grid for p in row if p != 0 and p.color == WHITE)
    game.black_pieces_left = sum(1 for row in grid for p in row if p != 0 and p.color == BLACK)
    game._update_status()


def _board_square(x, y):
    bx, by = x - BORDER, y - BORDER
    if bx < 0 or by < 0:
        return None, None
    row, col = by // Square, bx // Square
    if 0 <= row < 8 and 0 <= col < 8:
        return row, col
    return None, None


def _count_black_nonking(game):
    return sum(1 for row in game.board.board for p in row
               if p != 0 and p.color == BLACK and p.type != "King")


class AdventureGame(Game):
    """Game + bandeau d'objectif dans la bordure haute du plateau."""
    banner = ""

    def _panel_banner_lines(self):
        if not COMPACT or not self.banner:
            return []
        return [p.strip() for p in self.banner.split("•")]

    def _draw_hud(self):
        if COMPACT or not self.banner or self._ai_thinking:
            return
        s = _font(18, True).render(self.banner, True, COLOR_GOLD)
        self.win.blit(s, s.get_rect(center=(self._board_width // 2, BORDER // 2)))


def _evaluate(game, lv, captured, moves_used):
    """Retourne None (on continue), 'win', 'quit' ou ('lose', raison)."""
    st = game.status
    if st == "resign":
        return "quit"
    if game._promotion_pending:
        return None
    if st == "checkmate":
        return "win" if game.turn == BLACK else ("lose", "Vous avez été mis échec et mat.")
    if st == "stalemate":
        if game.turn == BLACK:
            return ("lose", "Pat : vous avez bloqué le roi adverse sans lui donner échec. "
                            "Laissez-lui une case libre ou donnez échec et mat.")
        return ("lose", "Pat : vous n'avez plus aucun coup légal sans être en échec. "
                        "La partie est nulle.")
    if st == "kings_draw":
        others = [p for row in game.board.board for p in row
                  if p != 0 and p.type != "King"]
        if not others:
            return ("lose", "Il ne reste que les deux rois : partie nulle.")
        return ("lose", "Matériel insuffisant : roi + un seul fou ou cavalier ne peut pas "
                        "mater. Partie nulle.")
    if lv["type"] == "capture" and captured >= lv["target"]:
        return "win"
    if moves_used >= lv["limit"] and game.turn == BLACK:
        return ("lose", "Vous avez utilisé tous vos coups.")
    return None


def compute_stars(lv, moves_used, undos, attempt):
    t = lv["type"]
    if t == "mate":
        return max(1, 3 - undos - (attempt - 1))
    lim = lv["limit"]
    hi, mid = {"boss": (0.5, 0.75), "capture": (0.7, 0.9)}.get(t, (0.6, 0.85))
    if moves_used <= lim * hi:
        return 3
    if moves_used <= lim * mid:
        return 2
    return 1


def _sq_name(row, col):
    return "abcdefgh"[col] + str(8 - row)


def _compute_hint(game, color=WHITE):
    """Meilleur coup de `color` (Blancs par défaut) « sur le moment » : (from_row, from_col, to_row, to_col) ou None."""
    import ai
    game._ai_thinking = True
    game.update_window()
    pygame.event.pump()
    game._ai_thinking = False
    res = ai.get_hint(game, color, depth=HELP_DEPTH, time_limit=HELP_MAX_SECONDS)
    if res is None:
        return None
    piece, row, col = res
    return (piece.row, piece.col, row, col)


def hint_step(game, color=WHITE):
    """
    Version non bloquante de _compute_hint : lance le calcul de l'aide dans un thread, puis
    renvoie (from_row, from_col, to_row, to_col) dès qu'il est prêt (None tant qu'il calcule).
    À appeler à chaque image ; un résultat périmé (un coup a été joué entre-temps) est ignoré.
    """
    import ai
    key = (len(game._history), len(game._undo_stack), game.turn)
    cur = getattr(game, "_hint_search", None)
    if cur is None:
        game._hint_search = (ai.AsyncSearch(game, color, HELP_DEPTH, HELP_MAX_SECONDS), key)
        return None
    search, skey = cur
    if not search.done:
        return None
    game._hint_search = None
    if skey != key:
        return None
    res = search.resolve(game)
    if res is None:
        return None
    piece, row, col = res
    return (piece.row, piece.col, row, col)


def play_level(win, clock, images, idx, attempt):
    """Joue un niveau. Retourne dict(result='win'|'lose'|'quit', stars, reason, moves)."""
    lv = LEVELS[idx]
    lw, lh = display.get_logical()
    game = AdventureGame(lw, lh, Rows, Cols, Square, win, images,
                         name_white="Vous", name_black="IA",
                         ai_color=BLACK, ai_depth=lv["depth"])
    if lv["fen"]:
        load_position(game, lv["fen"])
    start_black = _count_black_nonking(game)

    undos = 0
    prev_len = 0
    help_t0 = pygame.time.get_ticks()       # début de réflexion du joueur
    help_len = len(game._history)
    while True:
        clock.tick(60)
        moves_used = sum(1 for h in game._history if h["color"] == WHITE)
        captured = start_black - _count_black_nonking(game)
        if len(game._history) < prev_len:
            undos += 1
        prev_len = len(game._history)

        # Bandeau
        if lv["type"] == "capture":
            game.banner = "Pièces capturées : %d/%d   •   Coups : %d/%d" % (
                min(captured, lv["target"]), lv["target"], moves_used, lv["limit"])
        elif lv["type"] == "mate":
            game.banner = "Mat en %d   •   Coups : %d/%d" % (lv["mate_in"], moves_used, lv["limit"])
        else:
            game.banner = "Mat en %d coups max   •   Coups : %d/%d" % (
                lv["limit"], moves_used, lv["limit"])

        # Aide : le chrono repart à chaque coup (joué, de l'IA ou annulé)
        now = pygame.time.get_ticks()
        if len(game._history) != help_len:
            help_len = len(game._history)
            help_t0 = now
            game.hint_move = None
        waited = now - help_t0
        if (game.turn == WHITE and game.status in ("playing", "check") and not game._promotion_pending):
            if game.hint_move:
                game.banner = "AIDE : jouez %s - %s   •   Coups : %d/%d" % (
                    _sq_name(*game.hint_move[:2]), _sq_name(*game.hint_move[2:]), moves_used, lv["limit"])
            elif HELP_DELAY_MS - waited <= 10_000:
                game.banner += "   •   Aide dans %d s" % max(0, (HELP_DELAY_MS - waited + 999) // 1000)
            if waited >= HELP_DELAY_MS and not game.hint_move:
                game.hint_move = hint_step(game)
        else:
            help_t0 = now
            game.hint_move = None

        verdict = _evaluate(game, lv, captured, moves_used)
        if verdict is not None:
            break

        # Coup de l'IA
        if (game.turn == BLACK and game.status in ("playing", "check")
                and not game._promotion_pending):
            game.ai_step()      # calcul en arrière-plan : on continue d'afficher et d'écouter
        game.update_window()

        for event in display.get_events():
            if event.type == pygame.QUIT:
                _quit_all()
            elif _back_pressed(event):
                return dict(result="quit")
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_z and (pygame.key.get_mods() & pygame.KMOD_CTRL):
                    if game.status not in END_STATES and not game._promotion_pending:
                        game.undo_last_move()
                        game._update_status()
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                x, y = display.mouse_pos()
                if game._promotion_pending:
                    game.handle_promotion_click(x, y)
                else:
                    row, col = _board_square(x, y)
                    if row is not None:
                        game.handle_click(row, col)
                        if game.status == "playing":
                            game._update_status()
                    else:
                        game.handle_panel_click(x, y)

    if verdict == "quit":
        return dict(result="quit")

    # Dernière image : la position finale, sans l'écran de fin standard
    game._ai_thinking = False
    saved = game.status
    game.status = "playing"
    game.banner = ""
    game.update_window()
    game.status = saved

    moves_used = sum(1 for h in game._history if h["color"] == WHITE)
    if verdict == "win":
        return dict(result="win", moves=moves_used,
                    stars=compute_stars(lv, moves_used, undos, attempt))
    return dict(result="lose", moves=moves_used, reason=verdict[1])


# ══════════════════════════════════════════════════════════════════════
#  Écran de résultat
# ══════════════════════════════════════════════════════════════════════

def result_screen(win, clock, idx, outcome, gain, record):
    """Retourne 'next', 'retry' ou 'map'."""
    W, H = win.get_size()
    snapshot = win.copy()
    shade = pygame.Surface((W, H), pygame.SRCALPHA)
    shade.fill((0, 0, 0, 150))
    won = outcome["result"] == "win"
    has_next = won and idx + 1 < len(LEVELS)

    pw, ph = 600, 440
    rect = pygame.Rect(W // 2 - pw // 2, H // 2 - ph // 2, pw, ph)
    buttons = []
    if has_next:
        buttons.append(("Niveau suivant", "next", True))
    buttons.append(("Rejouer" if won else "Réessayer", "retry", not has_next))
    buttons.append(("Carte", "map", False))
    bw = 200 if len(buttons) == 3 else 230
    gap = 14
    total = bw * len(buttons) + gap * (len(buttons) - 1)
    bx = rect.centerx - total // 2
    rects = [pygame.Rect(bx + i * (bw + gap), rect.bottom - 86, bw, 56) for i in range(len(buttons))]

    f_title = _font(44, True)
    f_text = _font(22)
    f_small = _font(18)
    f_btn = _font(20, True)
    t = 0
    all_done = idx + 1 >= len(LEVELS)

    while True:
        t += clock.tick(60)
        mx, my = display.mouse_pos()
        for event in display.get_events():
            if event.type == pygame.QUIT:
                _quit_all()
            if _back_pressed(event):
                return "map"
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for r, (_, action, _) in zip(rects, buttons):
                    if r.collidepoint(event.pos):
                        return action
            if event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_SPACE):
                return buttons[0][1]

        win.blit(snapshot, (0, 0))
        win.blit(shade, (0, 0))
        _draw_panel(win, rect)

        if won:
            title = f_title.render("Niveau réussi !", True, COLOR_GOLD)
        else:
            title = f_title.render("Échec", True, (230, 110, 90))
        win.blit(title, title.get_rect(center=(rect.centerx, rect.y + 56)))

        if won:
            shown = min(outcome["stars"], 1 + t // 350)
            _draw_stars_row(win, rect.centerx, rect.y + 135, 30, shown)
            s = f_text.render("%d coup%s joué%s" % (outcome["moves"],
                              "s" if outcome["moves"] > 1 else "",
                              "s" if outcome["moves"] > 1 else ""), True, (210, 180, 110))
            win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 200)))
            if gain > 0:
                s = f_text.render("+%d" % gain, True, (255, 220, 120))
                win.blit(s, s.get_rect(center=(rect.centerx + 14, rect.y + 240)))
                _draw_coin(win, rect.centerx - s.get_width() // 2 - 6, rect.y + 240, 13)
            else:
                s = f_small.render("Pas de nouveau record : plus d'étoiles = plus d'or.",
                                   True, (150, 120, 60))
                win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 240)))
            if record and outcome["stars"] == 3:
                s = f_small.render("Score parfait !", True, (255, 220, 120))
                win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 275)))
            if all_done:
                s = f_small.render("Vous avez terminé l'aventure. Bravo !", True, (255, 220, 120))
                win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 310)))
        else:
            y = rect.y + 150
            for line in _wrap(f_text, outcome["reason"], rect.w - 100):
                s = f_text.render(line, True, (220, 180, 120))
                win.blit(s, s.get_rect(center=(rect.centerx, y)))
                y += 32
            s = f_small.render("Astuce : le bouton Annuler vous laisse tester d'autres coups.",
                               True, (150, 120, 60))
            win.blit(s, s.get_rect(center=(rect.centerx, rect.y + 260)))

        for r, (label, _, primary) in zip(rects, buttons):
            _draw_button(win, r, label, r.collidepoint(mx, my), primary, font=f_btn)
        display.present()


# ══════════════════════════════════════════════════════════════════════
#  Boucle du mode Aventure
# ══════════════════════════════════════════════════════════════════════

def run(win, clock, images):
    """Lance le mode Aventure. Retourne quand le joueur revient au menu."""
    progress = Progress.load()
    current = None
    focus = None
    while True:
        if current is None:
            current = map_screen(win, clock, progress, focus)
            if current is None:
                return
        focus = current
        if not level_intro(win, clock, progress, current):
            current = None
            continue

        attempt = 0
        while True:
            attempt += 1
            outcome = play_level(win, clock, images, current, attempt)
            if outcome["result"] == "quit":
                current = None
                break
            gain, record = 0, False
            if outcome["result"] == "win":
                gain, record = progress.record(current, outcome["stars"])
            action = result_screen(win, clock, current, outcome, gain, record)
            if action == "retry":
                continue
            if action == "next" and current + 1 < len(LEVELS):
                current += 1        # affiche la fenêtre de présentation du niveau suivant
            else:
                current = None
            break
