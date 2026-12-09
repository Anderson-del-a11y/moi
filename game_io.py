# -*- coding: utf-8 -*-
"""
game_io.py — Fonctions « autour » de la partie (mixin de Game) :
  • FEN : export (to_fen / copy_fen) et import (load_fen / paste_fen)
  • PGN : export (to_pgn / save_pgn)
  • Rejeu : parcourir les coups joués avec ◀ ▶ sans modifier la partie
  • Pendule : temps par camp + incrément (parties locales et contre l'IA ; en ligne c'est le serveur)
  • Messages courts à l'écran (notice) et petits boutons FEN / PGN / ◀ ▶
"""
import logging
import os
import time

import pygame

from constants import WHITE, BLACK, COLOR_GOLD, PANEL_PAD
from display import IS_ANDROID
from engine import Engine, START_FEN
import notation

logger = logging.getLogger(__name__)

FINISHED = ("checkmate", "stalemate", "kings_draw", "resign")
_CODE_TO_NAME = {"p": "Pawn", "r": "Rook", "n": "Knight", "b": "Bishop", "q": "Queen", "k": "King"}


def save_dir():
    """Dossier où sont enregistrées les parties PGN (variable CHESS_SAVE_DIR pour le changer)."""
    return os.environ.get("CHESS_SAVE_DIR") or os.path.join(os.path.expanduser("~"), "ChessParties")


def fmt_clock(seconds):
    s = max(0, int(seconds + 0.999))
    return "%d:%02d" % (s // 60, s % 60)


class GameIOMixin:
    def _io_init(self):
        self._clock_base = None          # (secondes, incrément) choisis au démarrage, ou None
        self._io_reset()

    def _io_reset_clock(self):
        base = self._clock_base
        self._clock = {WHITE: float(base[0]), BLACK: float(base[0])} if base else None
        self._clock_inc = base[1] if base else 0
        self._clock_last = None

    def _io_reset(self):
        """État propre à une partie (appelé aussi par Game.reset) ; la cadence choisie est conservée."""
        self._start_fen = START_FEN
        self._ai_tt = {}                 # table de transposition de l'IA, conservée pendant la partie
        base = self._clock_base
        self._clock = {WHITE: float(base[0]), BLACK: float(base[0])} if base else None
        self._clock_inc = base[1] if base else 0
        self._clock_last = None
        self._review_fens = None         # positions FEN du rejeu (None : pas de rejeu)
        self._review_index = None
        self._review_live = None
        self._notice = ""
        self._notice_until = 0
        self._tool_rects = {}

    # ────────────────────────────────────────────────────────────────── #
    #  Messages                                                            #
    # ────────────────────────────────────────────────────────────────── #
    def notice(self, text, seconds=4):
        self._notice = text
        self._notice_until = time.time() + seconds

    # ────────────────────────────────────────────────────────────────── #
    #  FEN                                                                 #
    # ────────────────────────────────────────────────────────────────── #
    def to_fen(self):
        e = Engine.from_game(self, self.turn)
        return e.to_fen(fullmove=len(self._history) // 2 + 1)

    def copy_fen(self):
        fen = self.to_fen()
        if self._clipboard_put(fen):
            self.notice("FEN copiée dans le presse-papiers")
        else:                                   # pas de presse-papiers (Android, serveur sans écran…)
            self.notice("FEN : " + fen, 8)
        return fen

    def paste_fen(self):
        """Charge la position FEN du presse-papiers (parties locales / contre l'IA seulement)."""
        if self.network is not None:
            self.notice("Import FEN impossible en ligne")
            return False
        text = self._clipboard_get()
        if not text:
            self.notice("Presse-papiers vide")
            return False
        try:
            self.load_fen(text.strip().splitlines()[0])
        except ValueError as exc:
            self.notice("FEN invalide : %s" % exc)
            return False
        self.notice("Position chargée")
        return True

    def _place_fen(self, fen):
        """Pose la position `fen` sur le plateau (pièces, trait, roque, en passant) sans toucher à
        l'historique. Lève ValueError si la FEN est invalide."""
        from Pieces import Pawn, Rook, Knight, Bishop, Queen, King
        cls = {"Pawn": Pawn, "Rook": Rook, "Knight": Knight, "Bishop": Bishop, "Queen": Queen, "King": King}
        Engine.from_fen(fen)                       # validation complète d'abord
        parts = fen.split()
        castle = parts[2] if len(parts) > 2 else "-"
        ep = parts[3] if len(parts) > 3 else "-"
        grid = [[0] * 8 for _ in range(8)]
        counts = {WHITE: 0, BLACK: 0}
        for r, rank in enumerate(parts[0].split("/")):
            c = 0
            for ch in rank:
                if ch.isdigit():
                    c += int(ch)
                    continue
                color = WHITE if ch.isupper() else BLACK
                name = _CODE_TO_NAME[ch.lower()]
                img = self.images["%s_%s" % ("w" if color == WHITE else "b", name.lower())]
                p = cls[name](self.square, img, color, name, r, c)
                if name == "Pawn":
                    p.first_move = (r == (6 if color == WHITE else 1))
                elif name in ("King", "Rook"):
                    p.has_moved = True
                grid[r][c] = p
                counts[color] += 1
                c += 1
        for sym, (r, kc, rc) in {"K": (7, 4, 7), "Q": (7, 4, 0), "k": (0, 4, 7), "q": (0, 4, 0)}.items():
            if sym in castle:
                grid[r][kc].has_moved = False
                grid[r][rc].has_moved = False
        self.board.board = grid
        self.turn = WHITE if parts[1] == "w" else BLACK
        self.white_pieces_left, self.black_pieces_left = counts[WHITE], counts[BLACK]
        self.en_passant_col = self.en_passant_row = None
        if ep != "-":
            col = "abcdefgh".index(ep[0])
            pawn_row = 4 if ep[1] == "3" else 3
            pawn = grid[pawn_row][col]
            if pawn != 0 and pawn.type == "Pawn":
                pawn.en_passant_vulnerable = True
                self.en_passant_col = col
                self.en_passant_row = pawn_row
        self.selected, self.valid_moves, self._promotion_pending = None, [], None

    def load_fen(self, fen):
        """Nouvelle partie à partir d'une position FEN. Lève ValueError si elle est invalide."""
        Engine.from_fen(fen)
        self.reset()
        self._place_fen(fen)
        self._start_fen = fen.strip()
        self._update_status()

    # ────────────────────────────────────────────────────────────────── #
    #  PGN                                                                 #
    # ────────────────────────────────────────────────────────────────── #
    def _result_tag(self):
        if self.status == "checkmate":
            return "0-1" if self.turn == WHITE else "1-0"
        if self.status in ("stalemate", "kings_draw"):
            return "1/2-1/2"
        if self.status == "resign":
            loser = self._resigned_color
            if loser == WHITE:
                return "0-1"
            if loser == BLACK:
                return "1-0"
        return "*"

    def to_pgn(self):
        moves, _ = notation.moves_from_squares(self._history, self._start_fen)
        headers = {"White": self.name_white, "Black": self.name_black}
        if self.ai_color is not None:
            headers["Annotator"] = "IA niveau %s" % self.ai_depth_label
        return notation.pgn(moves, headers, self._result_tag(), self._start_fen)

    def save_pgn(self, path=None):
        """Écrit la partie en PGN ; retourne le chemin écrit (None en cas d'échec)."""
        text = self.to_pgn()
        if path is None:
            path = os.path.join(save_dir(), time.strftime("partie_%Y%m%d_%H%M%S.pgn"))
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError:
            logger.exception("enregistrement PGN impossible : %s", path)
            self.notice("Échec de l'enregistrement PGN")
            return None
        self.notice("PGN : %s" % path, 6)
        return path

    # ────────────────────────────────────────────────────────────────── #
    #  Presse-papiers                                                      #
    # ────────────────────────────────────────────────────────────────── #
    def _clipboard_put(self, text):
        try:
            pygame.scrap.init()
            pygame.scrap.put_text(text)
            return True
        except Exception:                      # pas de presse-papiers : repli géré par l'appelant
            logger.warning("presse-papiers indisponible (écriture)", exc_info=True)
            return False

    def _clipboard_get(self):
        try:
            pygame.scrap.init()
            return pygame.scrap.get_text() or ""
        except Exception:
            logger.warning("presse-papiers indisponible (lecture)", exc_info=True)
            return ""

    # ────────────────────────────────────────────────────────────────── #
    #  Rejeu                                                               #
    # ────────────────────────────────────────────────────────────────── #
    @property
    def reviewing(self):
        return self._review_index is not None

    def can_review(self):
        if self._promotion_pending or self._ai_search is not None or not self._history:
            return False
        return self.network is None or self.status in FINISHED

    def review_step(self, delta):
        """◀ (delta<0) / ▶ (delta>0) : entre dans le rejeu si besoin et change de coup."""
        if not self.reviewing:
            if delta >= 0 or not self.can_review():
                return False
            self._review_enter()
        n = len(self._review_fens) - 1
        self._review_goto(max(0, min(n, self._review_index + delta)))
        if self._review_index == n:
            self.review_exit()
        return True

    def review_goto(self, index):
        if not self.reviewing:
            if not self.can_review():
                return False
            self._review_enter()
        self._review_goto(max(0, min(len(self._review_fens) - 1, index)))
        if self._review_index == len(self._review_fens) - 1:
            self.review_exit()
        return True

    def _review_enter(self):
        moves, _ = notation.moves_from_squares(self._history, self._start_fen)
        e = Engine.from_fen(self._start_fen)
        fens = [e.to_fen()]
        for m in moves:
            e.push(m)
            fens.append(e.to_fen())
        self._review_fens = fens
        self._review_live = {
            "board": [row[:] for row in self.board.board], "turn": self.turn,
            "wl": self.white_pieces_left, "bl": self.black_pieces_left,
            "ep": (self.en_passant_col, self.en_passant_row),
        }
        self._review_index = len(fens) - 1
        self.selected, self.valid_moves, self.hint_move = None, [], None

    def _review_goto(self, i):
        self._review_index = i
        self._place_fen(self._review_fens[i])

    def review_exit(self):
        live = self._review_live
        if live is not None:
            self.board.board = live["board"]
            self.turn = live["turn"]
            self.white_pieces_left, self.black_pieces_left = live["wl"], live["bl"]
            self.en_passant_col, self.en_passant_row = live["ep"]
        self._review_fens = self._review_live = self._review_index = None
        self.selected, self.valid_moves = None, []

    # ────────────────────────────────────────────────────────────────── #
    #  Pendule                                                             #
    # ────────────────────────────────────────────────────────────────── #
    def set_clock(self, seconds, increment=0):
        """Active la pendule (seconds par camp + increment par coup) ; seconds=None : sans limite."""
        self._clock_base = (seconds, increment) if seconds and self.network is None else None
        self._io_reset_clock()

    def clock_tick(self, now=None):
        """À appeler à chaque image. Retourne True si un drapeau vient de tomber."""
        if self._clock is None:
            return False
        now = time.monotonic() if now is None else now
        last, self._clock_last = self._clock_last, now
        running = (self.status in ("playing", "check") and not self._promotion_pending
                   and not self.reviewing and self._history)
        if last is None or not running:
            return False
        self._clock[self.turn] -= now - last
        if self._clock[self.turn] <= 0:
            self._clock[self.turn] = 0
            self._resigned_color = self.turn
            self._end_reason = "timeout"
            self.status = "resign"
            return True
        return False

    def _clock_after_move(self, mover):
        if self._clock is not None and self._clock_inc:
            self._clock[mover] += self._clock_inc

    # ────────────────────────────────────────────────────────────────── #
    #  Dessin : pendules, messages, bandeau de rejeu, boutons              #
    # ────────────────────────────────────────────────────────────────── #
    def _tag(self, text, x, y, color, right=False, fill=(12, 6, 2, 200)):
        lbl = self._fhud().render(text, True, color)
        w, h = lbl.get_width() + 14, lbl.get_height() + 6
        surf = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(surf, fill, (0, 0, w, h), border_radius=h // 2)
        surf.blit(lbl, (7, 3))
        self.win.blit(surf, (x - w if right else x, y))

    def _draw_io_overlays(self):
        bw = self._board_width
        if self._clock is not None:
            for color, y in ((BLACK, 3), (WHITE, self.height - 31)):
                low = self._clock[color] < 20
                col = (255, 110, 90) if low else (COLOR_GOLD if self.turn == color else (160, 120, 50))
                self._tag(fmt_clock(self._clock[color]), bw - 8, y, col, right=True)
        if self.reviewing:
            n = len(self._review_fens) - 1
            self._tag("REJEU  %d / %d   ← → naviguer · Échap quitter" % (self._review_index, n),
                      bw // 2 - 150, self.height // 2 - 14, (120, 200, 255), fill=(8, 20, 40, 225))
        if self._notice and time.time() < self._notice_until:
            self._tag(self._notice[:70], 8, self.height - 31, (235, 215, 150), fill=(30, 16, 4, 230))
        self._draw_tool_buttons()

    def _draw_tool_buttons(self):
        pw, ph, px = self._panel_width, self.height, self._board_width
        btn_h = 46 if IS_ANDROID else 36
        h = 28 if not IS_ANDROID else 40
        y = ph - PANEL_PAD - btn_h * 2 - 14 - h - 8
        labels = (("fen", "FEN"), ("pgn", "PGN"), ("prev", "◀"), ("next", "▶"))
        gap = 5
        w = (pw - 24 - gap * 3) // 4
        mouse = pygame.mouse.get_pos()
        font = self._fhist()
        self._tool_rects = {}
        for i, (key, text) in enumerate(labels):
            rect = pygame.Rect(px + 12 + i * (w + gap), y, w, h)
            self._tool_rects[key] = rect
            enabled = (key in ("fen", "pgn")) or (key == "prev" and (self.reviewing or self.can_review())) \
                or (key == "next" and self.reviewing)
            hov = enabled and rect.collidepoint(mouse)
            pygame.draw.rect(self.win, (55, 32, 8) if hov else (35, 20, 6), rect, border_radius=7)
            pygame.draw.rect(self.win, (220, 165, 50) if hov else (110, 72, 18), rect, 1, border_radius=7)
            col = COLOR_GOLD if enabled else (60, 42, 18)
            if key in ("prev", "next"):            # triangles dessinés : aucune police n'a ◀ ▶ partout
                cx, cy, a = rect.centerx, rect.centery, rect.height // 4
                d = -1 if key == "prev" else 1
                pygame.draw.polygon(self.win, col, [(cx + d * a, cy), (cx - d * a, cy - a), (cx - d * a, cy + a)])
            else:
                lbl = font.render(text, True, col)
                self.win.blit(lbl, lbl.get_rect(center=rect.center))

    def _tool_click(self, x, y):
        """Clic sur FEN / PGN / ◀ / ▶ : True si le clic a été traité."""
        for key, rect in self._tool_rects.items():
            if rect.collidepoint(x, y):
                if key == "fen":
                    self.copy_fen()
                elif key == "pgn":
                    self.save_pgn()
                elif key == "prev":
                    self.review_step(-1)
                elif key == "next":
                    self.review_step(+1)
                return True
        return False
