"""
rules.py — Règles d'échecs autonomes (sans Pygame) pour la validation côté serveur
==================================================================================
Mêmes conventions que le jeu :
  - plateau 8x8, ligne 0 = camp noir (haut), ligne 7 = camp blanc (bas)
  - couleurs "white" / "black", pièces "Pawn", "Rook", "Knight", "Bishop", "Queen", "King"
  - roque = déplacement du roi de 2 colonnes ; prise en passant ; promotion en D/T/F/C
  - fin de partie : mat, pat, ou seuls les deux rois restants (nulle) — comme le client.

Usage :
    pos = Position()
    pos.is_legal(6, 4, 4, 4)        # True
    needs_promo = pos.push(6, 4, 4, 4)
    pos.status()                    # "playing" | "check" | "checkmate" | "stalemate" | "kings_draw"
"""

WHITE, BLACK = "white", "black"
PROMOTION_TYPES = ("Queen", "Rook", "Bishop", "Knight")

_KNIGHT = [(-2, 1), (-2, -1), (-1, 2), (-1, -2), (1, 2), (1, -2), (2, 1), (2, -1)]
_KING = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
_ROOK_DIRS = [(-1, 0), (1, 0), (0, -1), (0, 1)]
_BISHOP_DIRS = [(-1, -1), (-1, 1), (1, -1), (1, 1)]


def other(color):
    return BLACK if color == WHITE else WHITE


def _inside(r, c):
    return 0 <= r < 8 and 0 <= c < 8


def initial_board():
    back = ["Rook", "Knight", "Bishop", "Queen", "King", "Bishop", "Knight", "Rook"]
    b = [[None] * 8 for _ in range(8)]
    for c, t in enumerate(back):
        b[0][c] = (BLACK, t)
        b[7][c] = (WHITE, t)
        b[1][c] = (BLACK, "Pawn")
        b[6][c] = (WHITE, "Pawn")
    return b


def is_attacked(board, r, c, by):
    """La case (r, c) est-elle attaquée par une pièce de la couleur `by` ?"""
    # pions : un pion `by` en (r - d, c ± 1) attaque (r, c)
    d = -1 if by == WHITE else 1
    for dc in (-1, 1):
        pr, pc = r - d, c + dc
        if _inside(pr, pc) and board[pr][pc] == (by, "Pawn"):
            return True
    for dr, dc in _KNIGHT:
        rr, cc = r + dr, c + dc
        if _inside(rr, cc) and board[rr][cc] == (by, "Knight"):
            return True
    for dr, dc in _KING:
        rr, cc = r + dr, c + dc
        if _inside(rr, cc) and board[rr][cc] == (by, "King"):
            return True
    for dirs, kinds in ((_ROOK_DIRS, ("Rook", "Queen")), (_BISHOP_DIRS, ("Bishop", "Queen"))):
        for dr, dc in dirs:
            rr, cc = r + dr, c + dc
            while _inside(rr, cc):
                p = board[rr][cc]
                if p is not None:
                    if p[0] == by and p[1] in kinds:
                        return True
                    break
                rr += dr
                cc += dc
    return False


class Position:
    def __init__(self):
        self.board = initial_board()
        self.turn = WHITE
        # droits de roque : (couleur, 'K'|'Q')
        self.castle = {(WHITE, "K"), (WHITE, "Q"), (BLACK, "K"), (BLACK, "Q")}
        self.ep = None            # case d'arrivée d'une prise en passant possible (row, col)
        self.promo = None         # (row, col, color) d'un pion en attente de promotion

    # ------------------------------------------------------------------ #
    def _king_pos(self, board, color):
        for r in range(8):
            for c in range(8):
                if board[r][c] == (color, "King"):
                    return (r, c)
        return None

    def _in_check(self, board, color):
        k = self._king_pos(board, color)
        return k is not None and is_attacked(board, k[0], k[1], other(color))

    def in_check(self):
        return self._in_check(self.board, self.turn)

    # ------------------------------------------------------------------ #
    def _pseudo_moves(self, r, c):
        """Coups possibles de la pièce en (r, c) sans tenir compte de l'échec au roi."""
        piece = self.board[r][c]
        color, kind = piece
        b = self.board
        out = []
        if kind == "Pawn":
            d = -1 if color == WHITE else 1
            start = 6 if color == WHITE else 1
            nr = r + d
            if _inside(nr, c) and b[nr][c] is None:
                out.append((nr, c))
                if r == start and b[nr + d][c] is None:
                    out.append((nr + d, c))
            for dc in (-1, 1):
                cc = c + dc
                if not _inside(nr, cc):
                    continue
                t = b[nr][cc]
                if t is not None and t[0] != color:
                    out.append((nr, cc))
                elif t is None and self.ep == (nr, cc):
                    out.append((nr, cc))
        elif kind == "Knight":
            for dr, dc in _KNIGHT:
                rr, cc = r + dr, c + dc
                if _inside(rr, cc) and (b[rr][cc] is None or b[rr][cc][0] != color):
                    out.append((rr, cc))
        elif kind == "King":
            for dr, dc in _KING:
                rr, cc = r + dr, c + dc
                if _inside(rr, cc) and (b[rr][cc] is None or b[rr][cc][0] != color):
                    out.append((rr, cc))
            out += self._castling_moves(r, c, color)
        else:
            dirs = []
            if kind in ("Rook", "Queen"):
                dirs += _ROOK_DIRS
            if kind in ("Bishop", "Queen"):
                dirs += _BISHOP_DIRS
            for dr, dc in dirs:
                rr, cc = r + dr, c + dc
                while _inside(rr, cc):
                    t = b[rr][cc]
                    if t is None:
                        out.append((rr, cc))
                    else:
                        if t[0] != color:
                            out.append((rr, cc))
                        break
                    rr += dr
                    cc += dc
        return out

    def _castling_moves(self, r, c, color):
        home = 7 if color == WHITE else 0
        if r != home or c != 4:
            return []
        b, foe, out = self.board, other(color), []
        if (color, "K") in self.castle and b[home][7] == (color, "Rook") \
                and b[home][5] is None and b[home][6] is None \
                and not any(is_attacked(b, home, cc, foe) for cc in (4, 5, 6)):
            out.append((home, 6))
        if (color, "Q") in self.castle and b[home][0] == (color, "Rook") \
                and all(b[home][cc] is None for cc in (1, 2, 3)) \
                and not any(is_attacked(b, home, cc, foe) for cc in (2, 3, 4)):
            out.append((home, 2))
        return out

    def _after(self, fr, fc, tr, tc):
        """Plateau obtenu après le coup (sans modifier self) — pour tester l'échec au roi."""
        b = [row[:] for row in self.board]
        piece = b[fr][fc]
        if piece[1] == "Pawn" and fc != tc and b[tr][tc] is None and self.ep == (tr, tc):
            b[fr][tc] = None                       # prise en passant
        b[tr][tc] = piece
        b[fr][fc] = None
        if piece[1] == "King" and abs(tc - fc) == 2:   # roque : déplacer la tour
            if tc > fc:
                b[tr][5], b[tr][7] = b[tr][7], None
            else:
                b[tr][3], b[tr][0] = b[tr][0], None
        return b

    def legal_moves_from(self, r, c):
        piece = self.board[r][c]
        if piece is None or piece[0] != self.turn:
            return []
        return [(tr, tc) for tr, tc in self._pseudo_moves(r, c)
                if not self._in_check(self._after(r, c, tr, tc), self.turn)]

    def all_legal_moves(self):
        res = []
        for r in range(8):
            for c in range(8):
                p = self.board[r][c]
                if p is not None and p[0] == self.turn:
                    res += [(r, c, tr, tc) for tr, tc in self.legal_moves_from(r, c)]
        return res

    def has_legal_move(self):
        for r in range(8):
            for c in range(8):
                p = self.board[r][c]
                if p is not None and p[0] == self.turn and self.legal_moves_from(r, c):
                    return True
        return False

    def is_legal(self, fr, fc, tr, tc):
        if not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 8
                   for v in (fr, fc, tr, tc)):
            return False
        if self.promo is not None:
            return False
        return (tr, tc) in self.legal_moves_from(fr, fc)

    # ------------------------------------------------------------------ #
    def push(self, fr, fc, tr, tc):
        """Joue un coup (supposé légal). Retourne True si un pion attend sa promotion
        (le tour ne change alors qu'après promote())."""
        b = self.board
        piece = b[fr][fc]
        color, kind = piece
        captured = b[tr][tc]
        new_ep = None
        if kind == "Pawn":
            if fc != tc and captured is None and self.ep == (tr, tc):
                b[fr][tc] = None
            if abs(tr - fr) == 2:
                new_ep = ((fr + tr) // 2, fc)
        if kind == "King" and abs(tc - fc) == 2:
            if tc > fc:
                b[tr][5], b[tr][7] = b[tr][7], None
            else:
                b[tr][3], b[tr][0] = b[tr][0], None
        b[tr][tc] = piece
        b[fr][fc] = None
        # droits de roque
        if kind == "King":
            self.castle.discard((color, "K"))
            self.castle.discard((color, "Q"))
        for (sr, sc) in ((fr, fc), (tr, tc)):
            for col, home in ((WHITE, 7), (BLACK, 0)):
                if sr == home and sc == 7:
                    self.castle.discard((col, "K"))
                if sr == home and sc == 0:
                    self.castle.discard((col, "Q"))
        self.ep = new_ep
        self.turn = other(color)
        if kind == "Pawn" and tr == (0 if color == WHITE else 7):
            self.promo = (tr, tc, color)
            return True
        return False

    def promote(self, row, col, ptype):
        """Termine une promotion en attente (le tour avait déjà changé dans push)."""
        if self.promo is None or self.promo[:2] != (row, col) or ptype not in PROMOTION_TYPES:
            return False
        self.board[row][col] = (self.promo[2], ptype)
        self.promo = None
        return True

    # ------------------------------------------------------------------ #
    def status(self):
        rest = [p[1] for row in self.board for p in row if p is not None and p[1] != "King"]
        # roi seul, ou roi + un seul fou/cavalier : mat impossible (nulle)
        if not rest or (len(rest) == 1 and rest[0] in ("Bishop", "Knight")):
            return "kings_draw"
        check = self.in_check()
        if not self.has_legal_move():
            return "checkmate" if check else "stalemate"
        return "check" if check else "playing"
