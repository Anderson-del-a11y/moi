"""
ui.py — Widgets pygame partagés (champ de saisie, boutons, sélecteurs…)
Style « bois sombre & or » identique au reste du jeu.
"""
import pygame
import display
from constants import COLOR_GOLD, LIGHT_SQUARE, DARK_SQUARE
import logging
logger = logging.getLogger(__name__)


TEXT_DIM   = (100, 75, 40)
TEXT_MID   = (180, 140, 60)
TEXT_LIGHT = (240, 220, 170)
OK_GREEN   = (60, 210, 100)
ERR_RED    = (210, 70, 70)


def make_font(size, bold=False):
    for name in ("Palatino Linotype", "Georgia", None):
        try:
            return pygame.font.SysFont(name, size, bold=bold)
        except Exception:
            logger.debug("police indisponible : essai suivant", exc_info=True)


def fit_text(font, text, max_w):
    """Raccourcit le texte avec « … » pour qu'il tienne dans max_w pixels."""
    if font.size(text)[0] <= max_w:
        return text
    while text and font.size(text + "…")[0] > max_w:
        text = text[:-1]
    return text + "…"


def draw_checkerboard_bg(win, w, h, sq=60):
    """Damier décoratif en arrière-plan."""
    for row in range(h // sq + 1):
        for col in range(w // sq + 1):
            color = LIGHT_SQUARE if (row + col) % 2 == 0 else DARK_SQUARE
            dimmed = tuple(max(0, c - 160) for c in color)   # très sombre, reste discret
            pygame.draw.rect(win, dimmed, (col * sq, row * sq, sq, sq))


def draw_panel(win, rect, radius=18):
    """Cadre sombre à liseré doré."""
    surf = pygame.Surface(rect.size, pygame.SRCALPHA)
    pygame.draw.rect(surf, (12, 6, 2, 228), (0, 0, rect.w, rect.h), border_radius=radius)
    pygame.draw.rect(surf, (140, 90, 25, 200), (0, 0, rect.w, rect.h), width=2, border_radius=radius)
    pygame.draw.rect(surf, (70, 44, 10, 100), (5, 5, rect.w - 10, rect.h - 10), width=1,
                     border_radius=max(4, radius - 3))
    win.blit(surf, rect.topleft)


def draw_title(win, font, text, cx, y, half_w=170):
    t = font.render(text, True, COLOR_GOLD)
    win.blit(t, t.get_rect(center=(cx, y)))
    pygame.draw.line(win, (120, 80, 20), (cx - half_w, y + 24), (cx + half_w, y + 24), 1)


class InputBox:
    """Champ de saisie de texte stylisé."""

    ACTIVE_BORDER   = (200, 160,  50)
    INACTIVE_BORDER = ( 80,  50,  20)
    TEXT_COLOR      = (240, 220, 170)
    CURSOR_COLOR    = (220, 180,  60)
    BG_ACTIVE       = ( 30,  18,   8, 200)
    BG_INACTIVE     = ( 20,  10,   4, 180)
    MAX_CHARS       = 20

    def __init__(self, x, y, w, h, font, placeholder="", max_chars=None, upper=False):
        self.rect        = pygame.Rect(x, y, w, h)
        self.font        = font
        self.placeholder = placeholder
        self.text        = ""
        self.active      = False
        self.max_chars   = max_chars or self.MAX_CHARS
        self.upper       = upper
        self._cursor_vis = True
        self._cursor_t   = 0

    def _add(self, s):
        if self.upper:
            s = s.upper()
        s = "".join(ch for ch in s if ch.isprintable())
        self.text += s[:self.max_chars - len(self.text)]

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN:
            self.active = self.rect.collidepoint(event.pos)
            if self.active:
                display.show_keyboard(True)      # clavier virtuel sur Android
        if event.type == pygame.KEYDOWN and self.active:
            if event.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            elif event.key not in (pygame.K_RETURN, pygame.K_TAB, pygame.K_ESCAPE):
                # PC : le caractère vient de KEYDOWN. Android : de TEXTINPUT (ci-dessous).
                if not display.IS_ANDROID:
                    self._add(event.unicode)
        if event.type == pygame.TEXTINPUT and self.active and display.IS_ANDROID:
            self._add(event.text)

    def update(self, dt):
        self._cursor_t += dt
        if self._cursor_t >= 500:
            self._cursor_vis = not self._cursor_vis
            self._cursor_t   = 0

    def draw(self, win):
        bg = pygame.Surface((self.rect.w, self.rect.h), pygame.SRCALPHA)
        bg.fill(self.BG_ACTIVE if self.active else self.BG_INACTIVE)
        win.blit(bg, self.rect.topleft)
        pygame.draw.rect(win, self.ACTIVE_BORDER if self.active else self.INACTIVE_BORDER,
                         self.rect, 2, border_radius=8)

        shown = self.text if self.text else self.placeholder
        color = self.TEXT_COLOR if self.text else TEXT_DIM
        surf  = self.font.render(fit_text(self.font, shown, self.rect.w - 24), True, color)
        win.blit(surf, (self.rect.x + 12, self.rect.y + (self.rect.h - surf.get_height()) // 2))

        if self.active and self._cursor_vis:
            cx = self.rect.x + 12 + min(self.font.size(self.text)[0], self.rect.w - 24) + 2
            pygame.draw.line(win, self.CURSOR_COLOR, (cx, self.rect.y + 8),
                             (cx, self.rect.y + self.rect.h - 8), 2)

    def get_value(self):
        return self.text.strip() if self.text.strip() else self.placeholder


class Button:
    """Bouton stylisé (peut être désactivé)."""

    def __init__(self, x, y, w, h, font, label, sub=None, sub_font=None):
        self.rect    = pygame.Rect(x, y, w, h)
        self.font    = font
        self.label   = label
        self.sub     = sub
        self.sub_font = sub_font
        self.enabled = True
        self._hover  = False

    def handle_event(self, event):
        if event.type == pygame.MOUSEMOTION:
            self._hover = self.rect.collidepoint(event.pos)
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.enabled and self.rect.collidepoint(event.pos):
                return True
        return False

    def draw(self, win):
        hot = self._hover and self.enabled
        bg = (50, 32, 10) if hot else (30, 18, 6)
        border = (220, 170, 60) if hot else ((140, 90, 25) if self.enabled else (70, 50, 25))
        pygame.draw.rect(win, bg, self.rect, border_radius=10)
        pygame.draw.rect(win, border, self.rect, 2, border_radius=10)
        col = COLOR_GOLD if hot else ((190, 145, 50) if self.enabled else (95, 75, 40))
        lbl = self.font.render(self.label, True, col)
        if self.sub and self.sub_font:
            win.blit(lbl, lbl.get_rect(center=(self.rect.centerx, self.rect.centery - 11)))
            sub = self.sub_font.render(fit_text(self.sub_font, self.sub, self.rect.w - 16), True,
                                       (130, 100, 45) if self.enabled else (80, 62, 35))
            win.blit(sub, sub.get_rect(center=(self.rect.centerx, self.rect.centery + 13)))
        else:
            win.blit(lbl, lbl.get_rect(center=self.rect.center))


class Segmented:
    """Sélecteur à plusieurs choix : [ Blancs | Noirs | Hasard ]."""

    def __init__(self, x, y, w, h, font, options, selected=0):
        self.rect     = pygame.Rect(x, y, w, h)
        self.font     = font
        self.options  = options           # [(label, valeur)]
        self.index    = selected
        self.cell_w   = w / len(options)

    @property
    def value(self):
        return self.options[self.index][1]

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 \
                and self.rect.collidepoint(event.pos):
            i = min(len(self.options) - 1, int((event.pos[0] - self.rect.x) / self.cell_w))
            self.index = i
            return True
        return False

    def draw(self, win):
        pygame.draw.rect(win, (20, 10, 4), self.rect, border_radius=9)
        for i, (label, _) in enumerate(self.options):
            cell = pygame.Rect(self.rect.x + int(i * self.cell_w), self.rect.y,
                               int(self.cell_w), self.rect.h)
            on = i == self.index
            if on:
                pygame.draw.rect(win, (95, 62, 14), cell.inflate(-4, -4), border_radius=7)
            t = self.font.render(label, True, COLOR_GOLD if on else (150, 115, 50))
            win.blit(t, t.get_rect(center=cell.center))
        pygame.draw.rect(win, (140, 90, 25), self.rect, 2, border_radius=9)
