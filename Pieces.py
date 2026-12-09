import pygame
from constants import WHITE, BLACK

class Piece:
    def __init__(self, square, image, color, piece_type, row, col):
        self.square     = square
        self.image      = image
        self.color      = color
        self.type       = piece_type
        self.row        = row
        self.col        = col
        self.x          = 0
        self.y          = 0
        self.available_moves = []
        self.calc_pos()

    def piece_move(self, row, col):
        self.row = row
        self.col = col
        self.calc_pos()

    def calc_pos(self):
        self.x = self.col * self.square
        self.y = self.row * self.square

    def clear_available_moves(self):
        self.available_moves = []

    def __repr__(self):
        return f"{self.color[0].upper()}{self.type[:2]}({self.row},{self.col})"


class Pawn(Piece):
    def __init__(self, square, image, color, piece_type, row, col):
        super().__init__(square, image, color, piece_type, row, col)
        self.first_move = True
        self.en_passant_vulnerable = False  # True on the turn after a double push

    def get_available_moves(self, row, col, board):
        self.clear_available_moves()
        direction  = -1 if self.color == WHITE else 1
        start_row  = 6  if self.color == WHITE else 1
        next_row   = row + direction

        # One step forward
        if 0 <= next_row < len(board) and board[next_row][col] == 0:
            self.available_moves.append((next_row, col))
            # Two steps forward from starting position
            next_row_2 = next_row + direction
            if row == start_row and 0 <= next_row_2 < len(board) and board[next_row_2][col] == 0:
                self.available_moves.append((next_row_2, col))

        # Diagonal captures
        for dcol in [-1, 1]:
            c = col + dcol
            if 0 <= c < len(board[0]) and 0 <= next_row < len(board):
                target = board[next_row][c]
                if target != 0 and target.color != self.color:
                    self.available_moves.append((next_row, c))

        # En passant
        for dcol in [-1, 1]:
            c = col + dcol
            if 0 <= c < len(board[0]):
                adjacent = board[row][c]
                if (adjacent != 0 and adjacent.type == "Pawn"
                        and adjacent.color != self.color
                        and adjacent.en_passant_vulnerable):
                    self.available_moves.append((next_row, c))

        return self.available_moves


class Rook(Piece):
    def __init__(self, square, image, color, piece_type, row, col):
        super().__init__(square, image, color, piece_type, row, col)
        self.has_moved = False

    def get_available_moves(self, row, col, board):
        self.clear_available_moves()
        directions = [(-1, 0), (1, 0), (0, -1), (0, 1)]
        for dr, dc in directions:
            r, c = row + dr, col + dc
            while 0 <= r < len(board) and 0 <= c < len(board[0]):
                if board[r][c] == 0:
                    self.available_moves.append((r, c))
                else:
                    if board[r][c].color != self.color:
                        self.available_moves.append((r, c))
                    break
                r += dr
                c += dc
        return self.available_moves


class Bishop(Piece):
    def __init__(self, square, image, color, piece_type, row, col):
        super().__init__(square, image, color, piece_type, row, col)

    def get_available_moves(self, row, col, board):
        self.clear_available_moves()
        for dr, dc in [(-1, -1), (-1, 1), (1, -1), (1, 1)]:
            r, c = row + dr, col + dc
            while 0 <= r < len(board) and 0 <= c < len(board[0]):
                if board[r][c] == 0:
                    self.available_moves.append((r, c))
                else:
                    if board[r][c].color != self.color:
                        self.available_moves.append((r, c))
                    break
                r += dr
                c += dc
        return self.available_moves


class Knight(Piece):
    def __init__(self, square, image, color, piece_type, row, col):
        super().__init__(square, image, color, piece_type, row, col)

    def get_available_moves(self, row, col, board):
        self.clear_available_moves()
        offsets = [
            (-2, 1), (-2, -1),
            (-1, 2), (-1, -2),
            (1,  2), (1,  -2),
            (2,  1), (2,  -1),
        ]
        for dr, dc in offsets:
            r, c = row + dr, col + dc
            if 0 <= r < len(board) and 0 <= c < len(board[0]):
                if board[r][c] == 0 or board[r][c].color != self.color:
                    self.available_moves.append((r, c))
        return self.available_moves


class Queen(Piece):
    def __init__(self, square, image, color, piece_type, row, col):
        super().__init__(square, image, color, piece_type, row, col)

    def get_available_moves(self, row, col, board):
        self.clear_available_moves()
        # Queen = Rook + Bishop directions
        for dr, dc in [(-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)]:
            r, c = row + dr, col + dc
            while 0 <= r < len(board) and 0 <= c < len(board[0]):
                if board[r][c] == 0:
                    self.available_moves.append((r, c))
                else:
                    if board[r][c].color != self.color:
                        self.available_moves.append((r, c))
                    break
                r += dr
                c += dc
        return self.available_moves


class King(Piece):
    def __init__(self, square, image, color, piece_type, row, col):
        super().__init__(square, image, color, piece_type, row, col)
        self.has_moved = False

    def get_available_moves(self, row, col, board):
        self.clear_available_moves()
        for dr, dc in [(-1,0),(-1,1),(0,1),(1,1),(1,0),(1,-1),(0,-1),(-1,-1)]:
            r, c = row + dr, col + dc
            if 0 <= r < len(board) and 0 <= c < len(board[0]):
                if board[r][c] == 0 or board[r][c].color != self.color:
                    self.available_moves.append((r, c))
        return self.available_moves