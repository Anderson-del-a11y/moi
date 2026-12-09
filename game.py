import logging
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from board import Board
from game_view import GameViewMixin
from game_rules import GameRulesMixin
from game_io import GameIOMixin
from Pieces import Rook
from constants import WHITE, BLACK, BORDER, BOARD_SIZE, PANEL_WIDTH
try:
    from ai import get_best_move, AsyncSearch
except ImportError:
    get_best_move = None
    AsyncSearch = None

logger = logging.getLogger(__name__)


class Game(GameViewMixin, GameRulesMixin, GameIOMixin):
    def __init__(self, width, height, rows, cols, square, win, images,
                 name_white="Blanc", name_black="Noir", ai_color=None, ai_depth=2,
                 network=None, my_color=None):
        self.win     = win
        self.images  = images
        self.square  = square
        self.width   = width
        self.height  = height
        self.rows    = rows
        self.cols    = cols

        self.name_white = name_white
        self.name_black = name_black

        # ai_color : couleur jouee par l'IA (WHITE ou BLACK), None = humain vs humain
        self.ai_color = ai_color
        self.ai_depth = ai_depth
        self.ai_depth_label = {1: "Facile", 2: "Facile+", 3: "Moyen", 4: "Difficile", 5: "Expert"}.get(ai_depth, f"Niv.{ai_depth}")

        # Réseau : NetworkClient ou None
        self.network   = network
        self.my_color  = my_color   # couleur du joueur local en mode réseau

        # Largeur du plateau seul (sans panneau)
        # Le plateau garde sa taille ; le panneau absorbe la largeur en plus (Android large)
        self._board_width = BOARD_SIZE + BORDER * 2
        self._panel_width = max(PANEL_WIDTH, width - self._board_width)

        self.board   = Board(self._board_width, height, rows, cols, square, win, images)
        self.selected        = None
        self.turn            = WHITE
        self.valid_moves     = []
        self.en_passant_col  = None
        self.en_passant_row  = None

        self.white_pieces_left = 16
        self.black_pieces_left = 16

        self.status      = "playing"
        self._move_count = 0
        self._ai_thinking = False
        self._ai_search = None       # AsyncSearch en cours (calcul de l'IA en arrière-plan)
        self._ai_search_key = None

        # Historique des coups pour l'interface
        self._history = []

        # Pile d'annulation : chaque entrée est un snapshot complet avant le coup
        self._undo_stack = []

        # Rect du bouton Annuler (calculé dans _draw_side_panel, utilisé pour les clics)
        self._undo_btn_rect = None

        # Rect du bouton Abandonner
        self._resign_btn_rect = None

        # Promotion en attente : (row, col, piece_color) ou None
        self._promotion_pending = None
        self._promo_rects = None
        self._network_move_in_progress = False
        self._result_sent = False
        self._resigned_color = None

        # Aide : coup conseillé (from_row, from_col, to_row, to_col) ou None — affiché en surbrillance
        self.hint_move = None
        self.hint_text = ""     # message d'aide affiché (ex. « AIDE : jouez e2 - e4 »)

        self._io_init()          # FEN / PGN / rejeu / pendule (game_io.py)

        # Fonts
        self._font_hud   = None
        self._font_big   = None
        self._font_small = None
        self._font_hist  = None


    def handle_click(self, row, col):
        if self.reviewing:
            return
        if self.status in ("checkmate", "stalemate", "kings_draw", "resign"):
            return
        # Bloquer les clics humains quand c'est le tour de l'IA
        if self.ai_color is not None and self.turn == self.ai_color:
            return
        # En mode réseau, bloquer si ce n'est pas notre tour
        if self.network is not None and self.turn != self.my_color:
            return
        # Bloquer si une promotion est en attente
        if self._promotion_pending:
            return
        self.select(row, col)
        self._update_status()

    def handle_panel_click(self, x, y):
        """Gère les clics dans le panneau latéral (FEN, PGN, rejeu, Annuler, Abandonner)."""
        if self._tool_click(x, y):
            return
        if self.reviewing:
            return
        if self._undo_btn_rect and self._undo_btn_rect.collidepoint(x, y):
            if (self.status not in ("checkmate", "stalemate", "kings_draw", "resign")
                    and not self._promotion_pending):
                # Pas d'annulation en mode réseau
                if self.network is None:
                    self.undo_last_move()
                    self._update_status()
        if self._resign_btn_rect and self._resign_btn_rect.collidepoint(x, y):
            if self.status in ("playing", "check") and not self._promotion_pending:
                if self.network is not None:
                    allowed = self.turn == self.my_color
                elif self.ai_color is not None:
                    allowed = self.turn != self.ai_color
                else:
                    allowed = True
                if allowed:
                    self._do_resign()

    def report_result_if_over(self):
        """
        Mode en ligne : annonce le mat / pat au serveur (une seule fois). Le serveur
        compare les rapports des deux joueurs. Les abandons sont gérés par le serveur.
        """
        if self.network is None or getattr(self, "_result_sent", False):
            return
        if self.status == "checkmate":
            # self.turn = camp qui est mat -> l'autre gagne
            result = "black" if self.turn == WHITE else "white"
        elif self.status in ("stalemate", "kings_draw"):
            result = "draw"
        else:
            return
        self._result_sent = True
        self.network.send_game_over(result)

    def _do_resign(self):
        """Le joueur actif abandonne la partie."""
        self._resigned_color = self.turn   # mémoriser qui abandonne
        self.status = "resign"
        if self.network is not None:
            self.network.send_resign()

    def apply_network_move(self, move_data: dict):
        """
        Applique un coup reçu de l'adversaire distant.
        Formats supportés :
          - coup normal  : {"from_row", "from_col", "to_row", "to_col"}
          - promotion    : {"type": "promotion", "row", "col", "piece_type"}
        """
        # Sous-message de promotion
        if move_data.get("type") == "promotion":
            row  = move_data["row"]
            col  = move_data["col"]
            ptype = move_data["piece_type"]
            piece = self.board.board[row][col]
            if piece != 0 and piece is not None and piece.type == "Pawn":
                self._promotion_pending = (row, col, piece.color)
                self._network_move_in_progress = True
                self.apply_promotion(ptype)
                self._network_move_in_progress = False
            return

        fr, fc = move_data["from_row"], move_data["from_col"]
        tr, tc = move_data["to_row"],   move_data["to_col"]

        piece = self.board.get_piece(fr, fc)
        if piece == 0 or piece is None:
            return
        self.selected    = piece
        self.valid_moves = self._legal_moves(piece)
        # Marquer le coup réseau pour que _post_move ne le renvoie pas au serveur
        self._network_move_in_progress = True
        self._try_move(tr, tc)
        self._network_move_in_progress = False
        self._update_status()

    # ────────────────────────────────────────────────────────────────── #
    #  Messages du serveur (mode en ligne)                                 #
    # ────────────────────────────────────────────────────────────────── #
    def handle_network_message(self, msg):
        """Traite un message du serveur reçu pendant la partie (appelé par main.py)."""
        mtype = msg.get("type")
        finished = self.status in ("checkmate", "stalemate", "kings_draw", "resign")
        if mtype == "move":
            data = msg.get("data", {})
            if self.reviewing:
                self.review_exit()
            if data.get("type") == "promotion":      # sous-message de promotion : pas de test de tour
                self.apply_network_move(data)
            elif self.turn != self.my_color:
                piece = self.board.get_piece(data["from_row"], data["from_col"])
                if piece != 0 and piece is not None and piece.color != self.my_color:
                    self.apply_network_move(data)
        elif mtype in ("resign", "disconnected"):
            if not finished:
                # le serveur indique qui abandonne (abandon, déconnexion, temps écoulé)
                loser = msg.get("color") or (BLACK if self.my_color == WHITE else WHITE)
                self._resigned_color = loser
                self._end_reason = msg.get("reason")
                self.status = "resign"
        elif mtype == "game_result" and not finished:      # partie terminée pendant une coupure
            result = msg.get("result")
            self._end_reason = msg.get("reason")
            if result in ("white", "black"):
                self._resigned_color = BLACK if result == "white" else WHITE
                self.status = "resign"
            else:
                self.status = "kings_draw"
        elif mtype == "opponent_disconnected":
            self.notice("%s s'est déconnecté — attente %ss…" % (msg.get("name", "L'adversaire"), msg.get("grace", "")), 8)
        elif mtype == "opponent_reconnected":
            self.notice("%s est de retour" % msg.get("name", "L'adversaire"))
        elif mtype == "reconnecting":
            self.notice("Connexion perdue — nouvelle tentative…", 8)
        elif mtype == "reconnected":
            self.notice("Reconnecté")
            if self.network is not None:
                self.network.request_sync()
        elif mtype == "resync":
            self.apply_resync(msg)
        elif mtype == "rating":
            delta = msg.get("delta", 0)
            self.notice("Classement Elo : %s (%+d)" % (msg.get("elo"), delta), 8)

    def apply_resync(self, msg):
        """Aligne la partie sur la position complète envoyée par le serveur (après une reconnexion) :
        on repart du début et on rejoue la liste des coups validés par le serveur."""
        moves = msg.get("moves", [])
        if self.reviewing:
            self.review_exit()
        if len(moves) == len(self._history) and msg.get("turn") == self.turn:
            return                                   # déjà à jour
        self.reset()
        for data in moves:
            self.apply_network_move(data)
        self._result_sent = False
        self._update_status()
        if msg.get("turn") != self.turn:
            logger.warning("resync : trait serveur %s ≠ client %s", msg.get("turn"), self.turn)

    def ai_step(self):
        """
        Version NON bloquante de do_ai_move(), à appeler à chaque image de la boucle.
        Premier appel : lance le calcul dans un thread. Appels suivants : ne font rien tant que
        le thread calcule (l'écran reste fluide), puis jouent le coup trouvé.
        Retourne True quand un coup de l'IA vient d'être joué.
        """
        if self.status in ("checkmate", "stalemate", "kings_draw", "resign"):
            self._ai_search, self._ai_thinking = None, False
            return False
        if self.ai_color is None or self.turn != self.ai_color or AsyncSearch is None or self.reviewing:
            return False
        key = (len(self._history), len(self._undo_stack), self.turn)
        if self._ai_search is None:
            self._ai_search = AsyncSearch(self, self.ai_color, self.ai_depth,
                                          use_book=True, tt=self._ai_tt)
            self._ai_search_key = key
            self._ai_thinking = True
            return False
        if not self._ai_search.done:
            return False
        search, self._ai_search, self._ai_thinking = self._ai_search, None, False
        if key != self._ai_search_key:
            return False          # la position a changé pendant le calcul : on recalcule
        result = search.resolve(self)
        if result is None:
            return False
        return self.do_ai_move(result)

    def do_ai_move(self, result=None):
        """Applique le coup de l'IA (calculé ici, de façon bloquante, si `result` est None).
        Retourne True si un coup a été joué."""
        if self.status in ("checkmate", "stalemate", "kings_draw"):
            return False
        if self.ai_color is None or self.turn != self.ai_color:
            return False
        if result is None:
            if get_best_move is None:
                return False
            result = get_best_move(self, self.ai_color, depth=self.ai_depth,
                                   use_book=True, tt=self._ai_tt)
        if result is None:
            return False
        piece, row, col = result
        # Sauvegarder l'état avant le coup IA
        self._save_snapshot()
        # Utiliser la logique normale de sélection + mouvement
        self.selected    = piece
        self.valid_moves = self._legal_moves(piece)
        moved = self._try_move(row, col)
        if moved:
            self._update_status()
        return moved

    def _save_snapshot(self):
        """
        Sauvegarde un snapshot complet de l'état du jeu avant un coup,
        afin de pouvoir l'annuler intégralement.
        """
        import copy

        # Copier le plateau case par case (objets Piece légers)
        board_copy = []
        for r in range(self.rows):
            row_copy = []
            for c in range(self.cols):
                p = self.board.board[r][c]
                if p == 0:
                    row_copy.append(0)
                else:
                    pc = copy.copy(p)   # copie superficielle suffisante
                    row_copy.append(pc)
            board_copy.append(row_copy)

        self._undo_stack.append({
            "board":              board_copy,
            "turn":               self.turn,
            "white_pieces_left":  self.white_pieces_left,
            "black_pieces_left":  self.black_pieces_left,
            "en_passant_col":     self.en_passant_col,
            "en_passant_row":     self.en_passant_row,
            "move_count":         self._move_count,
            "status":             self.status,
            "history":            list(self._history),
            "clock":              dict(self._clock) if self._clock else None,
        })

    def undo_last_move(self):
        """
        Annule le dernier coup joué en restaurant le snapshot précédent.
        En mode IA, annule deux coups (le coup humain ET la réponse IA)
        pour que ce soit de nouveau le tour du joueur humain.
        """
        if not self._undo_stack or self._ai_search is not None:
            return False        # rien à annuler, ou l'IA est en train de calculer

        # En mode IA : annuler 2 coups si possible (réponse IA + coup humain)
        steps = 2 if (self.ai_color is not None and len(self._undo_stack) >= 2) else 1
        # Mais si l'IA n'a pas encore joué (tout début), annuler 1 seul
        if self.ai_color is not None and len(self._undo_stack) == 1:
            steps = 1

        for _ in range(steps):
            if not self._undo_stack:
                break
            snap = self._undo_stack.pop()
            self._restore_snapshot(snap)

        self.selected    = None
        self.valid_moves = []
        return True

    def _restore_snapshot(self, snap):
        """Applique un snapshot sur l'état courant du jeu."""
        # Reconstruire le plateau à partir de la copie
        for r in range(self.rows):
            for c in range(self.cols):
                p = snap["board"][r][c]
                if p != 0:
                    p.row = r
                    p.col = c
                    p.x   = c * self.square
                    p.y   = r * self.square
                self.board.board[r][c] = p

        self.turn               = snap["turn"]
        self.white_pieces_left  = snap["white_pieces_left"]
        self.black_pieces_left  = snap["black_pieces_left"]
        self.en_passant_col     = snap["en_passant_col"]
        self.en_passant_row     = snap["en_passant_row"]
        self._move_count        = snap["move_count"]
        self.status             = snap["status"]
        self._history           = snap["history"]
        if self._clock is not None and snap.get("clock"):
            self._clock = dict(snap["clock"])
        self._promotion_pending = None

    def reset(self):
        self.board = Board(self._board_width, self.height, self.rows, self.cols,
                                         self.square, self.win, self.images)
        self.selected            = None
        self.turn                = WHITE
        self.valid_moves         = []
        self.en_passant_col      = None
        self.en_passant_row      = None
        self.white_pieces_left   = 16
        self.black_pieces_left   = 16
        self.status              = "playing"
        self._move_count         = 0
        self._ai_thinking        = False
        self._ai_search          = None
        self._ai_search_key      = None
        self._history            = []
        self._undo_stack         = []
        self._undo_btn_rect      = None
        self._resign_btn_rect    = None
        self._promotion_pending  = None
        self._resigned_color     = None
        self._io_reset()
        self._end_reason         = None


    # ═══════════════════════════════════════════════════════════════════ #
    #  Sélection & mouvement                                               #
    # ═══════════════════════════════════════════════════════════════════ #
    def select(self, row, col):
        if self.selected:
            # Sauvegarder avant d'essayer le coup
            self._save_snapshot()
            moved = self._try_move(row, col)
            if not moved:
                # Annuler le snapshot prématuré si le coup est invalide
                if self._undo_stack:
                    self._undo_stack.pop()
                self.selected    = None
                self.valid_moves = []
                piece = self.board.get_piece(row, col)
                if piece != 0 and piece.color == self.turn:
                    legal  = self._legal_moves(piece)
                    self.selected    = piece
                    self.valid_moves = legal
            return

        piece = self.board.get_piece(row, col)
        if piece != 0 and piece.color == self.turn:
            legal  = self._legal_moves(piece)
            # Autoriser la sélection même si bloqué, pour feedback visuel
            self.selected    = piece
            self.valid_moves = legal

    def _try_move(self, row, col):
        if (row, col) not in self.valid_moves:
            return False
        piece = self.selected

        # ---- Roque ----
        if piece.type == "King" and abs(col - piece.col) == 2:
            from_row_castle, from_col_castle = piece.row, piece.col
            self._do_castling(piece, row, col)
            self._post_move(piece, from_row_castle, from_col_castle, None)
            return True

        # ---- En passant ----
        ep_col = None
        if self._is_en_passant(piece, row, col):
            ep_col = self.en_passant_col

        self._clear_en_passant_flags()

        # ---- Double poussée de pion (en passant futur) ----
        new_ep_col = None
        if piece.type == "Pawn" and abs(row - piece.row) == 2:
            new_ep_col = piece.col

        # ---- Exécuter le mouvement ----
        from_pos  = (piece.row, piece.col)
        captured  = self.board.move(piece, row, col, self.images, ep_col)

        if captured and captured != 0:
            if captured.color == WHITE:
                self.white_pieces_left -= 1
            else:
                self.black_pieces_left -= 1

        if new_ep_col is not None:
            ep_pawn = self.board.board[row][new_ep_col]
            if ep_pawn != 0 and ep_pawn.type == "Pawn":
                ep_pawn.en_passant_vulnerable = True
            self.en_passant_col = new_ep_col
        else:
            self.en_passant_col = None
            self.en_passant_row = None

        self._post_move(piece, from_pos[0], from_pos[1], captured)

        # ---- Promotion du pion ----
        moved_piece = self.board.board[row][col]
        if moved_piece != 0 and moved_piece.type == "Pawn":
            promotion_row = 0 if moved_piece.color == WHITE else 7
            if row == promotion_row:
                self._promotion_pending = (row, col, moved_piece.color)
                # L'IA promeut toujours en Dame (c'est ce qu'elle a calculé)
                if self.ai_color is not None and moved_piece.color == self.ai_color:
                    self.apply_promotion("Queen")

        return True

    def apply_promotion(self, piece_type_str):
        """
        Remplace le pion promu par la pièce choisie.
        piece_type_str : "Queen", "Rook", "Bishop", "Knight"
        """
        if not self._promotion_pending:
            return
        from Pieces import Queen, Bishop, Knight
        row, col, color = self._promotion_pending
        ikey_prefix = "w" if color == WHITE else "b"
        type_to_ikey = {
            "Queen":  f"{ikey_prefix}_queen",
            "Rook":   f"{ikey_prefix}_rook",
            "Bishop": f"{ikey_prefix}_bishop",
            "Knight": f"{ikey_prefix}_knight",
        }
        type_to_cls = {"Queen": Queen, "Rook": Rook, "Bishop": Bishop, "Knight": Knight}
        ikey = type_to_ikey[piece_type_str]
        cls  = type_to_cls[piece_type_str]
        self.board.board[row][col] = cls(
            self.square, self.images[ikey], color, piece_type_str, row, col
        )
        self._promotion_pending = None
        if self._history:
            self._history[-1]["promo"] = piece_type_str      # pour le PGN (sous-promotions)

        # Envoyer le choix de promotion à l'adversaire en mode réseau
        is_network_move = getattr(self, '_network_move_in_progress', False)
        if self.network is not None and not is_network_move:
            self.network.send_move({
                "type":      "promotion",
                "row":       row,
                "col":       col,
                "piece_type": piece_type_str,
            })

        self._update_status()


    def handle_promotion_click(self, x, y):
        """Appelé depuis main.py quand _promotion_pending est actif."""
        if not self._promotion_pending:
            return
        if not hasattr(self, '_promo_rects') or self._promo_rects is None:
            return
        # En ligne : seul le propriétaire du pion choisit sa promotion
        if self.network is not None and self._promotion_pending[2] != self.my_color:
            return
        for ptype, rect in self._promo_rects.items():
            if rect.collidepoint(x, y):
                self.apply_promotion(ptype)
                return

    def _post_move(self, piece, from_row, from_col, captured):
        """Tâches communes après tout mouvement."""
        # Historique
        self._history.append({
            "color":    self.turn,
            "type":     piece.type,
            "from":     (from_row, from_col),
            "to":       (piece.row, piece.col),
            "captured": captured.type if (captured and captured != 0) else None,
        })
        self._move_count += 1

        # Envoyer le coup au serveur AVANT change_turn (self.turn est encore notre couleur ici)
        is_network_move = getattr(self, '_network_move_in_progress', False)
        if self.network is not None and not is_network_move and self.turn == self.my_color:
            self.network.send_move({
                "from_row": from_row, "from_col": from_col,
                "to_row":   piece.row, "to_col":   piece.col,
            })

        self._clock_after_move(self.turn)
        self.change_turn()

        self.selected    = None
        self.valid_moves = []

    def _do_castling(self, king, row, col):
        if col > king.col:
            rook_col, rook_dest = 7, col - 1
        else:
            rook_col, rook_dest = 0, col + 1
        rook = self.board.board[row][rook_col]
        self.board.board[king.row][king.col] = 0
        king.piece_move(row, col)
        self.board.board[row][col] = king
        king.has_moved = True
        self.board.apply_castling(king, rook, col, rook_dest)
        self._clear_en_passant_flags()
        self.en_passant_col = None


