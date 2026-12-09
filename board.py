import pygame
from Pieces import Pawn, Rook, Knight, Bishop, Queen, King
from constants import (
    WHITE, BLACK,
    LIGHT_SQUARE, DARK_SQUARE,
    BORDER, COMPACT, BORDER_OUTER, BORDER_INNER, COORD_COLOR,
    SEL_TINT, MOVE_DOT, CAPTURE_RING, CHECK_TINT,
    Square, Rows, Cols
)

COORD_LABELS = "abcdefgh"


class Board:
    def __init__(self, width, height, rows, cols, square, win, images, offset_x=0, offset_y=0):
        self.width   = width
        self.height  = height
        self.square  = square
        self.win     = win
        self.rows    = rows
        self.cols    = cols
        self.images  = images

        # ✅ Nouveau : décalage du plateau (pour éviter d'écraser le panneau)
        self.offset_x = offset_x
        self.offset_y = offset_y

        self.board   = []
        self._font   = None   # lazy-loaded
        self._create_board()

    # ------------------------------------------------------------------ #
    #  Setup                                                             #
    # ------------------------------------------------------------------ #
    def _create_board(self):
        self.board = [[0] * self.cols for _ in range(self.rows)]
        back_rank = [
            ("Rook","rook"),("Knight","knight"),("Bishop","bishop"),
            ("Queen","queen"),("King","king"),("Bishop","bishop"),
            ("Knight","knight"),("Rook","rook"),
        ]
        piece_class = {"Rook":Rook,"Knight":Knight,"Bishop":Bishop,"Queen":Queen,"King":King}
        for col, (ptype, ikey) in enumerate(back_rank):
            cls = piece_class[ptype]
            self.board[0][col] = cls(self.square, self.images[f"b_{ikey}"], BLACK, ptype, 0, col)
            self.board[7][col] = cls(self.square, self.images[f"w_{ikey}"], WHITE, ptype, 7, col)
        for col in range(self.cols):
            self.board[1][col] = Pawn(self.square, self.images["b_pawn"], BLACK, "Pawn", 1, col)
            self.board[6][col] = Pawn(self.square, self.images["w_pawn"], WHITE, "Pawn", 6, col)

    def _get_font(self, size=13):
        if self._font is None:
            try:
                self._font = pygame.font.SysFont("Palatino Linotype", size, bold=True)
            except Exception:
                self._font = pygame.font.SysFont("Georgia", size, bold=True)
        return self._font

    # ------------------------------------------------------------------ #
    #  Accessors / mutators                                             #
    # ------------------------------------------------------------------ #
    def get_piece(self, row, col):
        return self.board[row][col]

    def move(self, piece, row, col, images, en_passant_col=None):
        captured = self.board[row][col]
        if piece.type == "Pawn" and en_passant_col is not None:
            captured = self.board[piece.row][en_passant_col]
            self.board[piece.row][en_passant_col] = 0
        self.board[piece.row][piece.col] = 0
        self.board[row][col] = piece
        piece.piece_move(row, col)
        if piece.type == "Pawn":
            piece.first_move = False
        if piece.type in ("King", "Rook"):
            piece.has_moved = True
        # NOTE: la promotion du pion est gérée dans Game._try_move (choix interactif)
        return captured

    def apply_castling(self, king, rook, king_col, rook_col):
        self.board[rook.row][rook.col] = 0
        rook.piece_move(king.row, rook_col)
        self.board[king.row][rook_col] = rook
        rook.has_moved = True

    # ------------------------------------------------------------------ #
    #  Drawing                                                           #
    # ------------------------------------------------------------------ #
    def draw_frame(self):
        """Draw the decorative wooden border around the board (avec offset)."""
        full = pygame.Rect(self.offset_x, self.offset_y, self.width, self.height)
        pygame.draw.rect(self.win, BORDER_OUTER, full)

        inset = 4
        inner_rect = pygame.Rect(
            self.offset_x + inset,
            self.offset_y + inset,
            self.width - inset * 2,
            self.height - inset * 2
        )
        pygame.draw.rect(self.win, BORDER_INNER, inner_rect, 2)

        if COMPACT:      # bordure fine : les coordonnées sont dessinées dans les cases
            return

        # Coordinate labels
        font = self._get_font(14)
        for i in range(8):
            # File letters (a–h) — haut uniquement
            lbl = font.render(COORD_LABELS[i], True, COORD_COLOR)
            x   = self.offset_x + BORDER + i * self.square + self.square // 2 - lbl.get_width() // 2
            self.win.blit(lbl, (x, self.offset_y + 6))

            # Rank numbers (1–8) — gauche uniquement
            num = font.render(str(8 - i), True, COORD_COLOR)
            y   = self.offset_y + BORDER + i * self.square + self.square // 2 - num.get_height() // 2
            self.win.blit(num, (self.offset_x + 6, y))

        # Nom du joueur Blanc dans la bordure basse (centré)
        font_name = self._get_font(14)
        if hasattr(self, '_name_white') and self._name_white:
            is_active = getattr(self, '_white_active', False)
            col_name  = (240, 200, 60) if is_active else (160, 110, 40)
            name_surf = font_name.render(self._name_white, True, col_name)
            nx = self.offset_x + BORDER + (self.width - 2 * BORDER) // 2 - name_surf.get_width() // 2
            ny = self.offset_y + self.height - BORDER + (BORDER - name_surf.get_height()) // 2
            self.win.blit(name_surf, (nx, ny))

    def draw_board(self, selected_piece=None, king_in_check_pos=None):
        """Draw squares with subtle gradient tint, highlights, check overlay (avec offset)."""
        self.draw_frame()

        for row in range(self.rows):
            for col in range(self.cols):
                is_light = (row + col) % 2 == 0
                base     = LIGHT_SQUARE if is_light else DARK_SQUARE

                # Subtle inner gradient: corners slightly darker
                dist = ((row - 3.5) ** 2 + (col - 3.5) ** 2) ** 0.5
                dim  = int(dist * 1.5)
                r    = max(0, base[0] - dim)
                g    = max(0, base[1] - dim)
                b    = max(0, base[2] - dim)
                color = (r, g, b)

                bx   = self.offset_x + BORDER + col * self.square
                by   = self.offset_y + BORDER + row * self.square
                rect = pygame.Rect(bx, by, self.square, self.square)
                pygame.draw.rect(self.win, color, rect)

                # Selection highlight
                if selected_piece and (row, col) == (selected_piece.row, selected_piece.col):
                    hl = pygame.Surface((self.square, self.square), pygame.SRCALPHA)
                    hl.fill(SEL_TINT)
                    self.win.blit(hl, rect.topleft)

                # King in check
                if king_in_check_pos and (row, col) == king_in_check_pos:
                    ck = pygame.Surface((self.square, self.square), pygame.SRCALPHA)
                    ck.fill(CHECK_TINT)
                    self.win.blit(ck, rect.topleft)

        if COMPACT:
            self._draw_inner_coords()

    def _draw_inner_coords(self):
        """Mode compact : chiffres (1-8) en haut à gauche de la colonne a,
        lettres (a-h) en bas à droite de la rangée 1, dans la couleur opposée à la case."""
        font = self._get_font(14)
        sq = self.square
        for i in range(8):
            light = (i + 0) % 2 == 0
            col = DARK_SQUARE if light else LIGHT_SQUARE
            num = font.render(str(8 - i), True, col)
            self.win.blit(num, (self.offset_x + BORDER + 3,
                                self.offset_y + BORDER + i * sq + 2))
            light = (7 + i) % 2 == 0
            col = DARK_SQUARE if light else LIGHT_SQUARE
            lbl = font.render(COORD_LABELS[i], True, col)
            self.win.blit(lbl, (self.offset_x + BORDER + (i + 1) * sq - lbl.get_width() - 3,
                                self.offset_y + BORDER + 8 * sq - lbl.get_height() - 1))

    def draw_available_moves(self, moves, square):
        for row, col in moves:
            bx = self.offset_x + BORDER + col * square
            by = self.offset_y + BORDER + row * square
            if self.board[row][col] != 0:
                # Capture: tinted corner triangles + ring
                s = pygame.Surface((square, square), pygame.SRCALPHA)
                pygame.draw.circle(s, CAPTURE_RING, (square // 2, square // 2), square // 2 - 3, 5)
                self.win.blit(s, (bx, by))
            else:
                # Move: soft jade dot
                dot = pygame.Surface((square, square), pygame.SRCALPHA)
                pygame.draw.circle(dot, MOVE_DOT, (square // 2, square // 2), square // 7)
                self.win.blit(dot, (bx, by))

    def draw_pieces(self):
        for row in range(self.rows):
            for col in range(self.cols):
                piece = self.board[row][col]
                if piece != 0:
                    # ✅ ajout de l'offset
                    self.win.blit(piece.image, (self.offset_x + BORDER + piece.x, self.offset_y + BORDER + piece.y))