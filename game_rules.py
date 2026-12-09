"""game_rules.py — Règles côté interface : coups légaux, roque, échec / mat / pat, tour de jeu.
Mixin de Game (travaille sur le plateau Pygame).
"""
from Pieces import Rook
from constants import WHITE, BLACK


class GameRulesMixin:
    def _is_en_passant(self, piece, row, col):
        """Vérifie si un mouvement diagonal du pion est une prise en passant."""
        return (piece.type == "Pawn"
                and col != piece.col
                and self.board.board[row][col] == 0
                and self.en_passant_col is not None
                and col == self.en_passant_col)

    # ═══════════════════════════════════════════════════════════════════ #
    #  Génération des coups légaux                                         #
    # ═══════════════════════════════════════════════════════════════════ #
    def _legal_moves(self, piece):
        raw = list(piece.get_available_moves(piece.row, piece.col, self.board.board))
        if piece.type == "King":
            raw += self._castling_moves(piece)
        return [m for m in raw if self._simulate_is_legal(piece, m[0], m[1])]

    def _castling_moves(self, king):
        moves = []
        if king.has_moved:
            return moves
        row     = king.row
        attacks = self._all_enemy_attacks(self.board.board, king.color)
        # Côté roi
        rook_ks = self.board.board[row][7]
        if (isinstance(rook_ks, Rook) and rook_ks.color == king.color and not rook_ks.has_moved
                and all(self.board.board[row][c] == 0 for c in (5, 6))
                and not any((row, c) in attacks for c in (4, 5, 6))):
            moves.append((row, 6))
        # Côté dame
        rook_qs = self.board.board[row][0]
        if (isinstance(rook_qs, Rook) and rook_qs.color == king.color and not rook_qs.has_moved
                and all(self.board.board[row][c] == 0 for c in (1, 2, 3))
                and not any((row, c) in attacks for c in (2, 3, 4))):
            moves.append((row, 2))
        return moves

    def _simulate_is_legal(self, piece, row, col):
        orig_row, orig_col = piece.row, piece.col
        captured = self.board.board[row][col]
        ep_removed, ep_pos = None, None

        if (piece.type == "Pawn" and col != orig_col and captured == 0
                and self.en_passant_col is not None and col == self.en_passant_col):
            ep_pos     = (orig_row, self.en_passant_col)
            ep_removed = self.board.board[orig_row][self.en_passant_col]
            self.board.board[orig_row][self.en_passant_col] = 0

        self.board.board[orig_row][orig_col] = 0
        self.board.board[row][col] = piece
        piece.row, piece.col = row, col

        king_pos = self.get_king_pos(self.board.board)
        in_check = king_pos in self._all_enemy_attacks(self.board.board, self.turn)

        piece.row, piece.col = orig_row, orig_col
        self.board.board[orig_row][orig_col] = piece
        self.board.board[row][col] = captured
        if ep_pos:
            self.board.board[ep_pos[0]][ep_pos[1]] = ep_removed

        return not in_check

    # ═══════════════════════════════════════════════════════════════════ #
    #  Échec / Mat / Pat                                                   #
    # ═══════════════════════════════════════════════════════════════════ #
    def _only_kings_left(self):
        """
        Retourne True si le plateau ne contient plus que les deux rois.
        Dans ce cas, aucun des deux joueurs ne peut gagner → match nul.
        """
        rest = [p.type for row in self.board.board for p in row
                if p != 0 and p.type != "King"]
        # roi seul, ou roi + un seul fou/cavalier : mat impossible
        return not rest or (len(rest) == 1 and rest[0] in ("Bishop", "Knight"))

    def _update_status(self):
        # Ne pas écraser un abandon
        if self.status == "resign":
            return
        # Cas spécial : seulement les deux rois → match nul immédiat
        if self._only_kings_left():
            self.status = "kings_draw"
            return

        in_check  = self._is_in_check()
        has_legal = self._has_any_legal_move()
        if not has_legal:
            self.status = "checkmate" if in_check else "stalemate"
        elif in_check:
            self.status = "check"
        else:
            self.status = "playing"

    def _is_in_check(self):
        king_pos = self.get_king_pos(self.board.board)
        if not king_pos:
            return False
        return king_pos in self._all_enemy_attacks(self.board.board, self.turn)

    def _has_any_legal_move(self):
        for r in range(self.rows):
            for c in range(self.cols):
                piece = self.board.board[r][c]
                if piece != 0 and piece.color == self.turn:
                    if self._legal_moves(piece):
                        return True
        return False

    def _all_enemy_attacks(self, board, color):
        attacked = set()
        for r in range(len(board)):
            for c in range(len(board[r])):
                p = board[r][c]
                if p == 0 or p.color == color:
                    continue
                if p.type == "Pawn":
                    # Un pion n'attaque que ses deux diagonales (cases vides comprises)
                    dr = -1 if p.color == WHITE else 1
                    for dc in (-1, 1):
                        rr, cc = r + dr, c + dc
                        if 0 <= rr < len(board) and 0 <= cc < len(board[0]):
                            attacked.add((rr, cc))
                else:
                    attacked.update(p.get_available_moves(r, c, board))
        return attacked

    def get_king_pos(self, board):
        for r in range(len(board)):
            for c in range(len(board[r])):
                p = board[r][c]
                if p != 0 and p.type == "King" and p.color == self.turn:
                    return (r, c)
        return None

    def change_turn(self):
        self.turn = BLACK if self.turn == WHITE else WHITE

    def _clear_en_passant_flags(self):
        for r in range(self.rows):
            for c in range(self.cols):
                p = self.board.board[r][c]
                if p != 0 and p.type == "Pawn":
                    p.en_passant_vulnerable = False
