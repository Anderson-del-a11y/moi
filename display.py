"""
display.py — Affichage adaptatif (toutes tailles d'écran)
=========================================================
Le jeu dessine toujours sur une surface « logique » de taille fixe (Width x Height).
Cette surface est ensuite mise à l'échelle dans la fenêtre réelle en conservant
les proportions (bandes noires si besoin). La souris est convertie en coordonnées
logiques, donc aucun autre code n'a à se soucier de la taille réelle de l'écran.

  - Fenêtre redimensionnable à volonté
  - Taille initiale ajustée à l'écran (jamais plus grande que le bureau)
  - F11 : plein écran / fenêtré      Échap : quitte le plein écran
  - Compatible écrans haute densité (Windows : DPI awareness)
  - Android : plein écran automatique, tactile = souris, clavier virtuel
"""
import os
import sys
import pygame
import logging
logger = logging.getLogger(__name__)


# True quand le jeu tourne dans l'APK (python-for-android / Buildozer)
IS_ANDROID = ("ANDROID_ARGUMENT" in os.environ) or hasattr(sys, "getandroidapilevel")

_canvas = None          # surface logique sur laquelle tout est dessiné
_logical = (0, 0)
_windowed_size = (0, 0)
_fullscreen = False
_cache = {"size": None, "surf": None}


def _enable_dpi_awareness():
    """Évite le flou / les fenêtres trop grandes sur les écrans Windows mis à l'échelle."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            logger.debug("DPI awareness indisponible", exc_info=True)


def _fit_size(logical_w, logical_h):
    """Plus grande taille de fenêtre <= logique qui tient dans le bureau."""
    try:
        info = pygame.display.Info()
        dw, dh = info.current_w, info.current_h
    except Exception:
        logger.debug("taille d'écran inconnue : taille logique conservée", exc_info=True)
        return logical_w, logical_h
    if dw <= 0 or dh <= 0:
        return logical_w, logical_h
    # marge pour la barre de titre / barre des tâches
    scale = min(1.0, (dw * 0.96) / logical_w, (dh * 0.88) / logical_h)
    return max(320, int(logical_w * scale)), max(240, int(logical_h * scale))


def init(logical_w, logical_h, title="Échecs"):
    """Crée la fenêtre redimensionnable et retourne la surface logique."""
    global _canvas, _logical, _windowed_size
    _enable_dpi_awareness()
    pygame.display.set_caption(title)
    _logical = (logical_w, logical_h)
    if IS_ANDROID:
        # Plein écran natif ; la surface logique est mise à l'échelle (bandes noires)
        pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        _windowed_size = pygame.display.get_surface().get_size()
        # Adapter la surface logique au ratio réel de l'écran (supprime les bandes noires) :
        # la hauteur reste fixe, la largeur s'élargit (le surplus va au panneau latéral).
        sw, sh = _windowed_size
        if sw < sh:
            sw, sh = sh, sw
        if sw > 0 and sh > 0:
            logical_w = max(logical_w, min(int(logical_h * sw / sh), int(logical_h * 2.6)))
            _logical = (logical_w, logical_h)
    else:
        _windowed_size = _fit_size(logical_w, logical_h)
        pygame.display.set_mode(_windowed_size, pygame.RESIZABLE)
    _canvas = pygame.Surface(_logical).convert()
    return _canvas


def get_logical():
    """Taille de la surface logique (peut être plus large que Width sur Android)."""
    return _logical


def _layout():
    """Retourne (rect de destination dans la fenêtre, échelle)."""
    screen = pygame.display.get_surface()
    sw, sh = screen.get_size()
    lw, lh = _logical
    scale = min(sw / lw, sh / lh)
    dw, dh = max(1, int(lw * scale)), max(1, int(lh * scale))
    return pygame.Rect((sw - dw) // 2, (sh - dh) // 2, dw, dh), scale


def present():
    """Affiche la surface logique mise à l'échelle dans la fenêtre."""
    if _canvas is None:                      # utilisé sans init() (tests)
        pygame.display.update()
        return
    screen = pygame.display.get_surface()
    dest, _ = _layout()
    screen.fill((0, 0, 0))
    if dest.size == _logical:
        screen.blit(_canvas, dest.topleft)
    else:
        if _cache["size"] != dest.size:
            _cache["size"] = dest.size
            _cache["surf"] = pygame.Surface(dest.size).convert()
        pygame.transform.smoothscale(_canvas, dest.size, _cache["surf"])
        screen.blit(_cache["surf"], dest.topleft)
    pygame.display.flip()


def to_logical(pos):
    """Convertit une position fenêtre -> coordonnées logiques."""
    if _canvas is None:
        return pos
    dest, scale = _layout()
    return (int((pos[0] - dest.x) / scale), int((pos[1] - dest.y) / scale))


def mouse_pos():
    """Équivalent de pygame.mouse.get_pos() en coordonnées logiques."""
    return to_logical(pygame.mouse.get_pos())


def toggle_fullscreen():
    global _fullscreen, _windowed_size
    if _canvas is None or IS_ANDROID:       # déjà en plein écran sur Android
        return
    if not _fullscreen:
        _windowed_size = pygame.display.get_surface().get_size()
        pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    else:
        pygame.display.set_mode(_windowed_size, pygame.RESIZABLE)
    _fullscreen = not _fullscreen
    _cache["size"] = None


def get_events():
    """
    Remplace pygame.event.get() : convertit les positions de souris en
    coordonnées logiques et gère F11 / Échap (plein écran).
    """
    global _fullscreen
    out = []
    for e in pygame.event.get():
        # Android : ignorer les événements de cycle de vie pour ne pas quitter par erreur
        if IS_ANDROID and e.type in (getattr(pygame, "APP_WILLENTERBACKGROUND", -1),
                                     getattr(pygame, "APP_DIDENTERBACKGROUND", -1)):
            continue
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_F11:
                toggle_fullscreen()
                continue
            if e.key == pygame.K_ESCAPE and _fullscreen:
                toggle_fullscreen()
                continue
        if e.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            d = dict(e.dict)
            d["pos"] = to_logical(e.pos)
            if "rel" in d and _canvas is not None:
                _, scale = _layout()
                d["rel"] = (int(d["rel"][0] / scale), int(d["rel"][1] / scale))
            e = pygame.event.Event(e.type, d)
        out.append(e)
    return out


def show_keyboard(show=True):
    """Affiche / masque le clavier virtuel (Android). Sans effet sur PC."""
    if not IS_ANDROID:
        return
    try:
        if show:
            pygame.key.start_text_input()
        else:
            pygame.key.stop_text_input()
    except Exception:
        logger.debug("clavier virtuel : arrêt impossible", exc_info=True)
