import pygame
import sys
import os

def resource_path(relative_path):
    """Retourne le chemin vers une ressource (dev ET exe PyInstaller)."""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

# ------------------------------------------------------------------ #
#  Window & board geometry                                            #
# ------------------------------------------------------------------ #
BOARD_SIZE   = 680          # pixels for the 8x8 grid
# Mode compact (Android) : bordure décorative réduite pour agrandir le plateau.
# CHESS_COMPACT=1 permet de le tester sur PC.
COMPACT = (("ANDROID_ARGUMENT" in os.environ) or hasattr(sys, "getandroidapilevel")
           or bool(os.environ.get("CHESS_COMPACT")))
BORDER       = 14 if COMPACT else 40   # decorative border around the board
PANEL_PAD    = 40           # marge haute/basse du panneau latéral (indépendante de BORDER)
PANEL_WIDTH  = 260          # panneau latéral droit (stats & historique)
BOARD_OFFSET_X = 0          # le plateau commence à x=0
Width        = BOARD_SIZE + BORDER * 2 + PANEL_WIDTH
Height       = BOARD_SIZE + BORDER * 2
Rows, Cols   = 8, 8
Square       = BOARD_SIZE // Rows   # 85 px

# ------------------------------------------------------------------ #
#  Palette  –  luxury dark wood & ivory                               #
# ------------------------------------------------------------------ #
LIGHT_SQUARE   = (240, 217, 181)
DARK_SQUARE    = ( 94,  56,  27)

BORDER_OUTER   = ( 30,  18,   8)
BORDER_INNER   = (160, 100,  40)
COORD_COLOR    = (200, 160,  90)

SEL_TINT       = (255, 220,  50, 110)
MOVE_DOT       = (  0, 200, 120, 200)
CAPTURE_RING   = (220,  60,  60, 220)
CHECK_TINT     = (220,  30,  30, 150)

HUD_BG         = ( 18,  10,   4, 220)
COLOR_GOLD     = (255, 200,  60)
COLOR_SILVER   = (200, 200, 210)
COLOR_WHITE    = (255, 255, 255)
COLOR_BLACK    = (  0,   0,   0)

COLOR_BROWN    = DARK_SQUARE
COLOR_HIGHLIGHT = SEL_TINT
COLOR_CHECK     = CHECK_TINT

WHITE = "white"
BLACK = "black"


# ------------------------------------------------------------------ #
#  Image helpers                                                       #
# ------------------------------------------------------------------ #

def _crop_transparent_borders(surface):
    """
    Rogne les bordures entièrement transparentes autour de la pièce.
    Utile même avec des PNG déjà transparents pour bien centrer la pièce.
    """
    surface = surface.convert_alpha()
    w, h = surface.get_size()
    min_x, min_y = w, h
    max_x, max_y = 0, 0
    for y in range(h):
        for x in range(w):
            _, _, _, a = surface.get_at((x, y))
            if a > 10:
                if x < min_x: min_x = x
                if x > max_x: max_x = x
                if y < min_y: min_y = y
                if y > max_y: max_y = y
    if max_x <= min_x or max_y <= min_y:
        return surface
    cw = max_x - min_x + 1
    ch = max_y - min_y + 1
    cropped = pygame.Surface((cw, ch), pygame.SRCALPHA)
    cropped.blit(surface, (0, 0), (min_x, min_y, cw, ch))
    return cropped


def _add_drop_shadow(surface, offset=3, shadow_alpha=90):
    """
    Ajoute une ombre portée douce sous la pièce.
    Fonctionne uniquement si le fond est déjà transparent.
    """
    w, h    = surface.get_size()
    total_w = w + offset
    total_h = h + offset

    shadow  = pygame.Surface((total_w, total_h), pygame.SRCALPHA)
    for y in range(h):
        for x in range(w):
            _, _, _, a = surface.get_at((x, y))
            if a > 30:
                shadow.set_at((x + offset, y + offset),
                              (0, 0, 0, int(a * shadow_alpha / 255)))

    # Un seul passage de flou pour la douceur
    tmp = pygame.Surface((total_w, total_h), pygame.SRCALPHA)
    for y in range(1, total_h - 1):
        for x in range(1, total_w - 1):
            neighbors = [shadow.get_at((x + dx, y + dy))
                         for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
            avg_a = sum(c[3] for c in neighbors) // 9
            tmp.set_at((x, y), (0, 0, 0, avg_a))

    result = pygame.Surface((total_w, total_h), pygame.SRCALPHA)
    result.blit(tmp, (0, 0))
    result.blit(surface, (0, 0))
    return result


def load_assets(padding_ratio=0.06):
    
    path    = resource_path("chess_images")
    padding = int(Square * padding_ratio)
    inner   = Square - 2 * padding

    def load(name):
        # convert_alpha() préserve la transparence du PNG Canva
        raw     = pygame.image.load(os.path.join(path, name)).convert_alpha()
        cropped = _crop_transparent_borders(raw)

        cw, ch  = cropped.get_size()
        scale   = min(inner / cw, inner / ch)
        new_w   = int(cw * scale)
        new_h   = int(ch * scale)
        scaled  = pygame.transform.smoothscale(cropped, (new_w, new_h))

        shadowed = _add_drop_shadow(scaled, offset=3, shadow_alpha=90)
        sw, sh   = shadowed.get_size()

        canvas   = pygame.Surface((Square, Square), pygame.SRCALPHA)
        offset_x = (Square - sw) // 2
        offset_y = (Square - sh) // 2
        canvas.blit(shadowed, (offset_x, offset_y))
        return canvas

    images = {
        "b_knight": load("b knight.png"),
        "b_bishop": load("b bishop.png"),
        "b_king":   load("b king.png"),
        "b_pawn":   load("b pawn.png"),
        "b_queen":  load("b queen.png"),
        "b_rook":   load("b rook.png"),
        "w_knight": load("w knight.png"),
        "w_bishop": load("w bishop.png"),
        "w_king":   load("w king.png"),
        "w_pawn":   load("w pawn.png"),
        "w_queen":  load("w queen.png"),
        "w_rook":   load("w rook.png"),
    }
    return images