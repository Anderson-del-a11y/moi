"""game_view.py — Affichage de la partie (plateau, panneau latéral, historique, écran de fin).
Mixin de Game : aucune logique de règles ici.
"""
import math
import pygame
from display import present as _present, mouse_pos as _mouse_pos, IS_ANDROID
from constants import (
    WHITE, BLACK,
    COLOR_GOLD,
    BORDER,
    PANEL_PAD, COMPACT,
)
import logging
logger = logging.getLogger(__name__)



class GameViewMixin:
    # ═══════════════════════════════════════════════════════════════════ #
    #  Panneau d'historique des coups (côté gauche)                        #
    # ═══════════════════════════════════════════════════════════════════ #
    PIECE_SYMBOLS = {
        "King": "♔", "Queen": "♕", "Rook": "♖",
        "Bishop": "♗", "Knight": "♘", "Pawn": "♙",
    }

    COL_LETTERS = "abcdefgh"

    # ─────────────────────────────────────────────────────────────────── #
    #  Fonts                                                               #
    # ─────────────────────────────────────────────────────────────────── #
    def _fhud(self):
        if not self._font_hud:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_hud = pygame.font.SysFont(name, 18, bold=True)
                    break
                except Exception:
                    logger.debug("police indisponible : essai suivant", exc_info=True)
        return self._font_hud

    def _fbig(self):
        if not self._font_big:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_big = pygame.font.SysFont(name, 52, bold=True)
                    break
                except Exception:
                    logger.debug("police indisponible : essai suivant", exc_info=True)
        return self._font_big

    def _fsmall(self):
        if not self._font_small:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_small = pygame.font.SysFont(name, 22)
                    break
                except Exception:
                    logger.debug("police indisponible : essai suivant", exc_info=True)
        return self._font_small

    def _fhist(self):
        if not self._font_hist:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_hist = pygame.font.SysFont(name, 13)
                    break
                except Exception:
                    logger.debug("police indisponible : essai suivant", exc_info=True)
        return self._font_hist

    # ═══════════════════════════════════════════════════════════════════ #
    #  Main loop                                                           #
    # ═══════════════════════════════════════════════════════════════════ #
    def update_window(self):
        king_pos = self.get_king_pos(self.board.board) if self.status == "check" else None
        # Passer le nom du joueur Blanc au board pour l'afficher dans la bordure basse
        self.board._name_white  = self.name_white
        self.board._white_active = (self.turn == WHITE)
        self.board.draw_board(self.selected, king_pos)
        self._draw_player_tags()

        self.board.draw_available_moves(self.valid_moves, self.square)
        self._draw_hint()
        self.board.draw_pieces()
        self._draw_hud()
        self._draw_side_panel()
        self._draw_io_overlays()
        if self._ai_thinking:
            self._draw_ai_thinking()

        if self.status in ("checkmate", "stalemate", "kings_draw", "resign") and not self.reviewing:
            self._draw_end_screen()
        elif self._promotion_pending and (self.network is None
                or self._promotion_pending[2] == self.my_color):
            self._draw_promotion_menu()

        _present()

    def _draw_hint(self):
        """Surligne le coup conseillé (case de départ en bleu, case d'arrivée en vert, clignotant)."""
        if not self.hint_move:
            return
        if self.hint_text and not COMPACT:
            t = self._fhud().render(self.hint_text, True, COLOR_GOLD)
            self.win.blit(t, t.get_rect(center=(self._board_width // 2, BORDER // 2)))
        fr, fc, tr, tc = self.hint_move
        sq = self.square
        pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 220.0)
        for (r, c), col in (((fr, fc), (60, 170, 255)), ((tr, tc), (70, 230, 120))):
            x = self.board.offset_x + BORDER + c * sq
            y = self.board.offset_y + BORDER + r * sq
            s = pygame.Surface((sq, sq), pygame.SRCALPHA)
            s.fill((*col, int(70 + 80 * pulse)))
            pygame.draw.rect(s, (*col, 255), (0, 0, sq, sq), 4)
            self.win.blit(s, (x, y))
        # flèche légère entre les deux cases
        cx1 = self.board.offset_x + BORDER + fc * sq + sq // 2
        cy1 = self.board.offset_y + BORDER + fr * sq + sq // 2
        cx2 = self.board.offset_x + BORDER + tc * sq + sq // 2
        cy2 = self.board.offset_y + BORDER + tr * sq + sq // 2
        pygame.draw.line(self.win, (70, 230, 120), (cx1, cy1), (cx2, cy2), 5)
        pygame.draw.circle(self.win, (70, 230, 120), (cx2, cy2), 11)

    def _draw_promotion_menu(self):
        """
        Affiche un panneau central permettant de choisir la pièce de promotion.
        Stocke les rects des 4 boutons dans self._promo_rects.
        """
        if not self._promotion_pending:
            return
        _, _, color = self._promotion_pending

        # Fond semi-transparent
        overlay = pygame.Surface((self._board_width, self.height), pygame.SRCALPHA)
        overlay.fill((4, 2, 0, 200))
        self.win.blit(overlay, (0, 0))

        choices = [
            ("Queen",  "♕" if color == WHITE else "♛", "Dame"),
            ("Rook",   "♖" if color == WHITE else "♜", "Tour"),
            ("Bishop", "♗" if color == WHITE else "♝", "Fou"),
            ("Knight", "♘" if color == WHITE else "♞", "Cavalier"),
        ]

        panel_w, panel_h = 460, 200
        px = (self._board_width - panel_w) // 2
        py = (self.height - panel_h) // 2

        # Panneau principal
        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (18, 9, 3, 245), (0, 0, panel_w, panel_h), border_radius=18)
        pygame.draw.rect(panel, (160, 100, 30, 220), (0, 0, panel_w, panel_h), width=3, border_radius=18)
        pygame.draw.rect(panel, (80, 50, 10, 140), (6, 6, panel_w-12, panel_h-12), width=1, border_radius=14)
        self.win.blit(panel, (px, py))

        cx = self._board_width // 2
        font_title = self._fsmall()
        font_big   = self._fbig()
        font_small = self._fhist()

        title = font_title.render("Choisissez la pièce de promotion", True, (200, 160, 50))
        self.win.blit(title, title.get_rect(center=(cx, py + 28)))
        pygame.draw.line(self.win, (120, 80, 20), (px + 30, py + 48), (px + panel_w - 30, py + 48), 1)

        # 4 boutons côte à côte
        btn_w, btn_h = 88, 100
        gap = (panel_w - 4 * btn_w) // 5
        mouse_pos = _mouse_pos()
        self._promo_rects = {}

        for i, (ptype, symbol, label) in enumerate(choices):
            bx = px + gap + i * (btn_w + gap)
            by = py + 62
            rect = pygame.Rect(bx, by, btn_w, btn_h)
            hovered = rect.collidepoint(mouse_pos)

            bg_col = (55, 32, 8) if hovered else (28, 15, 4)
            bd_col = (220, 170, 50) if hovered else (100, 65, 18)
            pygame.draw.rect(self.win, bg_col, rect, border_radius=10)
            pygame.draw.rect(self.win, bd_col, rect, 2, border_radius=10)

            # Symbole unicode grande taille
            sym_surf = font_big.render(symbol, True, (230, 195, 80) if hovered else (170, 130, 50))
            self.win.blit(sym_surf, sym_surf.get_rect(center=(bx + btn_w // 2, by + 48)))

            # Label texte
            lbl_surf = font_small.render(label, True, (200, 160, 60) if hovered else (130, 95, 35))
            self.win.blit(lbl_surf, lbl_surf.get_rect(center=(bx + btn_w // 2, by + btn_h - 12)))

            self._promo_rects[ptype] = rect

    # ═══════════════════════════════════════════════════════════════════ #
    #  Indicateur de calcul IA                                             #
    # ═══════════════════════════════════════════════════════════════════ #
    def _draw_ai_thinking(self):
        """Affiche un léger halo bleuté pendant que l'IA calcule."""
        overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        overlay.fill((20, 60, 120, 30))
        self.win.blit(overlay, (0, 0))
        font = self._fhud()
        txt  = font.render("⚙  IA en train de calculer son coup...", True, (160, 220, 255))
        if COMPACT:      # bordure fine : le message va dans le panneau, sous le titre
            cx = self._board_width + self._panel_width // 2
            small = self._fhist().render("IA en train de calculer…", True, (160, 220, 255))
            self.win.blit(small, small.get_rect(center=(cx, PANEL_PAD + 34)))
            return
        cx   = self.width // 2
        cy   = BORDER // 2
        self.win.blit(txt, txt.get_rect(center=(cx, cy)))

    #  HUD — tour en cours + pièces capturées                              #
    # ═══════════════════════════════════════════════════════════════════ #
    def _panel_banner_lines(self):
        """Lignes d'objectif à afficher dans le panneau (vide par défaut ; surchargé par l'aventure)."""
        return []

    def _draw_hud(self):
        # ---- (indicateur de tour déplacé dans le panneau latéral) ----
        # ---- (compteurs de pièces capturées déplacés dans le panneau latéral) ----
        pass

    def _move_notation(self, entry):
        sym   = self.PIECE_SYMBOLS.get(entry["type"], "?")
        fr    = entry["from"]
        to    = entry["to"]
        cap   = "×" if entry["captured"] else "-"
        col_f = self.COL_LETTERS[fr[1]]
        row_f = str(8 - fr[0])
        col_t = self.COL_LETTERS[to[1]]
        row_t = str(8 - to[0])
        return f"{sym} {col_f}{row_f}{cap}{col_t}{row_t}"

    def _draw_history_panel(self):
        """
        Petit panneau transparent en haut à gauche avec les 10 derniers coups.
        """
        if not self._history:
            return

        font     = self._fhist()
        line_h   = 16
        max_show = 12
        recent   = self._history[-max_show:]

        panel_w  = 150
        panel_h  = len(recent) * line_h + 20
        px       = 4
        py       = BORDER

        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (10, 5, 2, 170), (0, 0, panel_w, panel_h),
                         border_radius=6)
        pygame.draw.rect(panel, (100, 65, 20, 120), (0, 0, panel_w, panel_h),
                         width=1, border_radius=6)
        self.win.blit(panel, (px, py))

        for i, entry in enumerate(recent):
            notation = self._move_notation(entry)
            color    = (220, 200, 150) if entry["color"] == WHITE else (160, 130, 80)
            prefix   = "●" if entry["color"] == WHITE else "○"
            txt      = font.render(f"{prefix} {notation}", True, color)
            self.win.blit(txt, (px + 6, py + 10 + i * line_h))

    # ═══════════════════════════════════════════════════════════════════ #
    #  Panneau latéral droit — stats & historique                          #
    # ═══════════════════════════════════════════════════════════════════ #
    def _draw_side_panel(self):
        """
        Panneau à droite du plateau contenant :
          - Titre décoratif
          - Numéro de tour en cours
          - Pièces capturées (Blancs / Noirs)
          - Historique des 20 derniers coups
        """
        bw   = self._board_width          # largeur du plateau seul
        px   = bw                         # x de départ du panneau
        pw   = self._panel_width
        ph   = self.height

        # ── Fond du panneau ─────────────────────────────────────────────
        panel_bg = pygame.Surface((pw, ph), pygame.SRCALPHA)
        panel_bg.fill((14, 7, 2, 255))
        self.win.blit(panel_bg, (px, 0))

        # Liseré gauche doré
        pygame.draw.line(self.win, (100, 65, 20), (px, 0), (px, ph), 2)

        font_title = self._fhud()
        font_val   = self._fsmall()
        font_hist  = self._fhist()
        font_small = self._fhist()

        cx = px + pw // 2   # centre horizontal du panneau
        y  = PANEL_PAD      # curseur vertical

        # ── Titre ───────────────────────────────────────────────────────
        title_str = ((getattr(self.network, "label", "") or "PARTIE EN LIGNE")
                     if self.network else "PARTIE")
        title = font_title.render(title_str, True, (160, 110, 30))
        self.win.blit(title, title.get_rect(center=(cx, y)))
        y += title.get_height() + 6
        pygame.draw.line(self.win, (80, 50, 15), (px + 16, y), (px + pw - 16, y), 1)
        y += 10

        # ── Objectif (mode aventure, bordure fine) ───────────────────────
        for line in self._panel_banner_lines():
            surf = font_val.render(line, True, COLOR_GOLD)
            self.win.blit(surf, surf.get_rect(center=(cx, y + surf.get_height() // 2)))
            y += surf.get_height() + 4
        if self._panel_banner_lines():
            y += 6

        # ── Badge connexion réseau ────────────────────────────────────────
        if self.network is not None:
            connected = self.network.connected
            dot_c  = (60, 210, 100) if connected else (200, 60, 60)
            status = "Connecté" if connected else "Déconnecté"
            net_tile = pygame.Surface((pw - 20, 26), pygame.SRCALPHA)
            pygame.draw.rect(net_tile, (18, 10, 3, 200), (0, 0, pw - 20, 26), border_radius=6)
            self.win.blit(net_tile, (px + 10, y))
            pygame.draw.circle(self.win, dot_c, (px + 22, y + 13), 5)
            lbl_net = font_hist.render(status, True, dot_c)
            self.win.blit(lbl_net, (px + 32, y + (26 - lbl_net.get_height()) // 2))
            # Afficher quelle couleur on joue
            side_str = "Vous jouez : Blancs" if self.my_color == WHITE else "Vous jouez : Noirs"
            lbl_side = font_hist.render(side_str, True, (150, 115, 45))
            self.win.blit(lbl_side, (px + pw - 16 - lbl_side.get_width(), y + (26 - lbl_side.get_height()) // 2))
            y += 34

        # ── Niveau IA ────────────────────────────────────────────────────
        if self.ai_color is not None:
            stars = {1: "★☆☆", 2: "★★☆", 3: "★★★"}.get(self.ai_depth, "?")
            diff_colors = {1: (80, 180, 80), 2: (220, 165, 50), 3: (200, 60, 60)}
            diff_col = diff_colors.get(self.ai_depth, COLOR_GOLD)

            diff_tile = pygame.Surface((pw - 20, 30), pygame.SRCALPHA)
            pygame.draw.rect(diff_tile, (18, 10, 3, 210), (0, 0, pw - 20, 30), border_radius=6)
            pygame.draw.rect(diff_tile, (*diff_col, 120), (0, 0, pw - 20, 30), width=1, border_radius=6)
            self.win.blit(diff_tile, (px + 10, y))

            lbl_diff  = font_small.render("Niveau IA :", True, (140, 100, 35))
            lbl_stars = font_small.render(f"{self.ai_depth_label}  {stars}", True, diff_col)
            self.win.blit(lbl_diff,  (px + 16, y + (30 - lbl_diff.get_height()) // 2))
            self.win.blit(lbl_stars, (px + pw - 16 - lbl_stars.get_width(), y + (30 - lbl_stars.get_height()) // 2))
            y += 38

        # ── Tour en cours ────────────────────────────────────────────────
        # Fond de la tuile tour
        tile_h = 46
        tile = pygame.Surface((pw - 20, tile_h), pygame.SRCALPHA)
        pygame.draw.rect(tile, (25, 14, 4, 220), (0, 0, pw - 20, tile_h), border_radius=8)
        pygame.draw.rect(tile, (100, 65, 20, 160), (0, 0, pw - 20, tile_h), width=1, border_radius=8)
        self.win.blit(tile, (px + 10, y))

        lbl_tour = font_small.render("TOUR", True, (130, 90, 30))
        val_tour = font_val.render(str(self._move_count + 1), True, COLOR_GOLD)
        self.win.blit(lbl_tour, (px + 18, y + 6))
        self.win.blit(val_tour, (px + pw - 18 - val_tour.get_width(), y + (tile_h - val_tour.get_height()) // 2))
        y += tile_h + 12

        # ── Joueur actif ─────────────────────────────────────────────────
        active_name  = self.name_white if self.turn == WHITE else self.name_black
        active_color = (240, 240, 240) if self.turn == WHITE else (40, 40, 40)
        active_bg    = (200, 200, 200) if self.turn == WHITE else (40, 25, 8)

        dot_tile = pygame.Surface((pw - 20, 30), pygame.SRCALPHA)
        pygame.draw.rect(dot_tile, (*active_bg[:3], 60), (0, 0, pw - 20, 30), border_radius=6)
        self.win.blit(dot_tile, (px + 10, y))

        dot_col = (240, 240, 240) if self.turn == WHITE else (20, 20, 20)
        pygame.draw.circle(self.win, dot_col, (px + 22, y + 15), 7)
        pygame.draw.circle(self.win, (100, 80, 40), (px + 22, y + 15), 7, 1)

        active_lbl = font_small.render(f"Au tour de  {active_name}", True, COLOR_GOLD)
        self.win.blit(active_lbl, (px + 34, y + (30 - active_lbl.get_height()) // 2))
        y += 38

        # ── Séparateur ───────────────────────────────────────────────────
        pygame.draw.line(self.win, (60, 38, 12), (px + 16, y), (px + pw - 16, y), 1)
        y += 10

        # ── Pièces capturées ─────────────────────────────────────────────
        cap_title = font_title.render("CAPTURES", True, (130, 88, 25))
        self.win.blit(cap_title, cap_title.get_rect(center=(cx, y)))
        y += cap_title.get_height() + 8

        cap_white = 16 - self.white_pieces_left
        cap_black = 16 - self.black_pieces_left

        for label, count, dot_c in [
            (self.name_white, cap_white, (230, 230, 230)),
            (self.name_black, cap_black, (20, 20, 20)),
        ]:
            row_tile = pygame.Surface((pw - 20, 34), pygame.SRCALPHA)
            pygame.draw.rect(row_tile, (20, 11, 3, 180), (0, 0, pw - 20, 34), border_radius=6)
            self.win.blit(row_tile, (px + 10, y))

            pygame.draw.circle(self.win, dot_c, (px + 22, y + 17), 6)
            pygame.draw.circle(self.win, (90, 65, 25), (px + 22, y + 17), 6, 1)

            name_s = font_small.render(label, True, (190, 150, 65))
            self.win.blit(name_s, (px + 34, y + (34 - name_s.get_height()) // 2))

            # Barre de progression + compteur
            bar_x  = px + 10
            bar_y  = y + 26
            bar_w  = pw - 20
            bar_fill = int((count / 15) * bar_w) if count > 0 else 0
            # Fond barre
            pygame.draw.rect(self.win, (35, 20, 6), (bar_x, bar_y, bar_w, 6), border_radius=3)
            if bar_fill > 0:
                pygame.draw.rect(self.win, COLOR_GOLD, (bar_x, bar_y, bar_fill, 6), border_radius=3)

            count_s = font_val.render(str(count), True, COLOR_GOLD)
            self.win.blit(count_s, (px + pw - 18 - count_s.get_width(), y + (28 - count_s.get_height()) // 2))

            y += 42

        # ── Séparateur ───────────────────────────────────────────────────
        y += 4
        pygame.draw.line(self.win, (60, 38, 12), (px + 16, y), (px + pw - 16, y), 1)
        y += 10

        # ── Historique des coups ─────────────────────────────────────────
        hist_title = font_title.render("HISTORIQUE", True, (130, 88, 25))
        self.win.blit(hist_title, hist_title.get_rect(center=(cx, y)))
        y += hist_title.get_height() + 6

        if self._history:
            line_h   = 15
            max_show = min(20, (ph - y - PANEL_PAD - 40) // line_h)
            recent   = self._history[-max_show:]

            for i, entry in enumerate(recent):
                notation = self._move_notation(entry)
                is_white = entry["color"] == WHITE
                prefix   = "●" if is_white else "○"
                col_txt  = (210, 185, 120) if is_white else (140, 110, 55)
                num_txt  = font_hist.render(f"{prefix}", True, col_txt)
                not_txt  = font_hist.render(notation, True, col_txt)
                self.win.blit(num_txt, (px + 14, y + i * line_h))
                self.win.blit(not_txt, (px + 28, y + i * line_h))
        else:
            empty = font_hist.render("Aucun coup joué", True, (70, 50, 20))
            self.win.blit(empty, empty.get_rect(center=(cx, y + 10)))

        # ── Bouton Abandonner ─────────────────────────────────────────────
        btn_w, btn_h = pw - 24, (46 if IS_ANDROID else 36)
        btn_x = px + 12
        resign_btn_y = ph - PANEL_PAD - btn_h * 2 - 14
        can_resign = (
            (self.status in ("playing", "check") and self.network is None)
            or (self.network is not None and self.turn == self.my_color and self.status in ("playing", "check"))
        )

        self._resign_btn_rect = pygame.Rect(btn_x, resign_btn_y, btn_w, btn_h)
        mouse_pos = _mouse_pos()
        hovered_resign = self._resign_btn_rect.collidepoint(mouse_pos) and can_resign

        if can_resign:
            rbg = (55, 12, 8)  if hovered_resign else (35, 8, 6)
            rbd = (210, 80, 60) if hovered_resign else (120, 45, 30)
            rtx = (240, 110, 90) if hovered_resign else (180, 70, 50)
        else:
            rbg = (22, 12, 4)
            rbd = (50, 32, 10)
            rtx = (60, 42, 18)

        pygame.draw.rect(self.win, rbg, self._resign_btn_rect, border_radius=8)
        pygame.draw.rect(self.win, rbd, self._resign_btn_rect, 1, border_radius=8)
        resign_lbl = font_hist.render("🏳  Abandonner", True, rtx)
        self.win.blit(resign_lbl, resign_lbl.get_rect(center=self._resign_btn_rect.center))

        # ── Bouton Annuler ────────────────────────────────────────────────
        btn_y = ph - PANEL_PAD - btn_h - 6
        can_undo = bool(self._undo_stack) and self.status not in ("checkmate", "stalemate", "kings_draw", "resign")

        self._undo_btn_rect = pygame.Rect(btn_x, btn_y, btn_w, btn_h)

        # Couleur selon disponibilité + survol
        hovered   = self._undo_btn_rect.collidepoint(mouse_pos) and can_undo

        if can_undo:
            bg_col  = (55, 32, 8)  if hovered else (35, 20, 6)
            bd_col  = (220, 165, 50) if hovered else (110, 72, 18)
            tx_col  = COLOR_GOLD    if hovered else (170, 125, 40)
        else:
            bg_col  = (22, 12, 4)
            bd_col  = (50, 32, 10)
            tx_col  = (60, 42, 18)

        pygame.draw.rect(self.win, bg_col, self._undo_btn_rect, border_radius=8)
        pygame.draw.rect(self.win, bd_col, self._undo_btn_rect, 1, border_radius=8)

        btn_lbl = font_hist.render("↩  Annuler le coup", True, tx_col)
        self.win.blit(btn_lbl, btn_lbl.get_rect(center=self._undo_btn_rect.center))

    # ═══════════════════════════════════════════════════════════════════ #
    #  Écran de fin de partie                                              #
    # ═══════════════════════════════════════════════════════════════════ #
    def _draw_end_screen(self):
        # Vignette sombre (plateau seulement)
        overlay = pygame.Surface((self._board_width, self.height), pygame.SRCALPHA)
        overlay.fill((4, 2, 0, 190))
        self.win.blit(overlay, (0, 0))

        # ---- Panneau principal ----
        panel_w, panel_h = 500, 280
        px = (self._board_width  - panel_w) // 2
        py = (self.height - panel_h) // 2

        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (18, 9, 3, 240), (0, 0, panel_w, panel_h),
                         border_radius=20)
        # Liseré double doré
        pygame.draw.rect(panel, (160, 100, 30, 220), (0, 0, panel_w, panel_h),
                         width=3, border_radius=20)
        pygame.draw.rect(panel, (80, 50, 10, 140), (6, 6, panel_w-12, panel_h-12),
                         width=1, border_radius=16)
        self.win.blit(panel, (px, py))

        cx = self._board_width  // 2
        cy = self.height // 2

        if self.status == "resign":
            resigned_name = (self.name_white
                             if getattr(self, '_resigned_color', None) == WHITE
                             else self.name_black)
            winner_name   = (self.name_black
                             if getattr(self, '_resigned_color', None) == WHITE
                             else self.name_white)
            winner_icon   = ("♚" if getattr(self, '_resigned_color', None) == WHITE
                             else "♔")
            main_msg  = f"{winner_name} gagne !"
            reason    = getattr(self, "_end_reason", None)
            if reason == "timeout":
                sub_msg = f"{resigned_name} a dépassé le temps imparti"
            elif reason in ("disconnect", "leave"):
                sub_msg = f"{resigned_name} a quitté la partie"
            else:
                sub_msg = f"{resigned_name} a abandonné après {self._move_count} coups"
        elif self.status == "checkmate":
            winner      = self.name_black if self.turn == WHITE else self.name_white
            winner_icon = "♚" if self.turn == WHITE else "♔"
            main_msg    = f"{winner} gagne !"
            sub_msg     = f"Échec et mat en {self._move_count} coups"
        elif self.status == "kings_draw":
            winner_icon = "♔♚"
            main_msg    = "Match nul"
            sub_msg     = "Il ne reste plus que les deux rois"
        else:
            winner_icon = "½"
            main_msg    = "Partie nulle"
            sub_msg     = "Pat — aucun coup légal"

        # Icône
        fi   = self._fbig()
        icon = fi.render(winner_icon, True, COLOR_GOLD)
        self.win.blit(icon, icon.get_rect(center=(cx, py + 65)))

        # Séparateur doré
        pygame.draw.line(self.win, (140, 90, 20),
                         (px + 40, py + 105), (px + panel_w - 40, py + 105), 1)

        # Message principal
        fm   = self._fbig()
        tx   = fm.render(main_msg, True, COLOR_GOLD)
        self.win.blit(tx, tx.get_rect(center=(cx, py + 145)))

        # Sous-titre
        fs  = self._fsmall()
        sub = fs.render(sub_msg, True, (180, 150, 80))
        self.win.blit(sub, sub.get_rect(center=(cx, py + 190)))

        # Score pièces
        score_txt = (f"Blancs : {16 - self.white_pieces_left} capturées   "
                     f"  Noirs : {16 - self.black_pieces_left} capturées")
        score = self._fhist().render(score_txt, True, (150, 120, 60))
        self.win.blit(score, score.get_rect(center=(cx, py + 225)))

        # Instruction
        if self.network is not None:
            again = "revenir au salon"
        else:
            again = "rejouer"
        restart = fs.render((f"Touchez l'écran pour {again}" if IS_ANDROID
                             else f"Appuyer sur  ESPACE  pour {again}"), True, (120, 90, 40))
        self.win.blit(restart, restart.get_rect(center=(cx, py + 258)))

    def _draw_player_tags(self):
        """
        Affiche uniquement le nom du joueur Noir en haut du plateau.
        Le joueur Blanc et l'indicateur de tour sont dans le panneau latéral.
        """
        if COMPACT:      # bordure fine : les noms sont déjà dans le panneau latéral
            return
        font = self._fhud()
        pad  = 6

        is_active = self.turn == BLACK
        dot_col   = (240, 200, 60) if is_active else (60, 40, 15)
        txt_col   = COLOR_GOLD     if is_active else (160, 120, 50)

        lbl    = font.render(self.name_black, True, txt_col)
        lw, lh = lbl.get_size()
        tag_w  = lw + pad * 2 + 16
        tag_h  = lh + pad
        tag_x  = BORDER
        tag_y  = 4

        tag = pygame.Surface((tag_w, tag_h), pygame.SRCALPHA)
        pygame.draw.rect(tag, (12, 6, 2, 180), (0, 0, tag_w, tag_h),
                         border_radius=tag_h // 2)
        if is_active:
            pygame.draw.rect(tag, (160, 110, 20, 200), (0, 0, tag_w, tag_h),
                             width=1, border_radius=tag_h // 2)
        self.win.blit(tag, (tag_x, tag_y))

        dot_r = 5
        pygame.draw.circle(self.win, dot_col,
                           (tag_x + pad + dot_r, tag_y + tag_h // 2), dot_r)
        self.win.blit(lbl, (tag_x + pad + dot_r * 2 + 4,
                            tag_y + (tag_h - lh) // 2))
