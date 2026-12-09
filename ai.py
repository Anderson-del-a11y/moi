"""
ai.py — Interface IA du jeu d'échecs.

Le moteur est engine.py (alpha-bêta, approfondissement itératif, quiétude, table de transposition).
L'ancien minimax sur les objets Pygame a été supprimé : il n'y a plus qu'un seul moteur de recherche.
Arbitrage des règles côté serveur : rules.py (validé contre engine.py et python-chess par les tests).

Options utiles en partie « Contre l'IA » (désactivées pour l'aventure et l'aide, qui doivent rester
reproductibles) :
  use_book=True  → livre d'ouvertures (book.py)
  tt=<dict>      → table de transposition conservée d'un coup à l'autre (voir Game._ai_tt)
Multi-cœurs optionnel : variable CHESS_WORKERS (voir parallel.py).
"""
import logging
import threading

logger = logging.getLogger(__name__)

# Garde-fou : une recherche ne dépasse jamais ce délai (utile sur un téléphone lent). Mettre None
# pour une recherche strictement reproductible (génération / vérification des niveaux).
SAFETY_SECONDS = 12.0


def get_best_move(game, ai_color, depth=2, time_limit="default", use_book=False, tt=None):
    """
    Calcule et retourne le meilleur coup pour `ai_color` avec le moteur rapide (engine.py).
    depth : 1-2 = facile (sans quiétude), 3 = moyen, 4+ = difficile / expert (plus profond).
    Retourne (piece, row, col) ou None si aucun coup disponible.
    """
    from engine import Engine
    e = Engine.from_game(game, ai_color)
    m = _choose(e, depth, SAFETY_SECONDS if time_limit == "default" else time_limit, use_book, tt)
    return _to_board_move(game, m)


def get_hint(game, color, depth=5, time_limit=4.0):
    """Meilleur coup « sur le moment » pour `color` : retourne (piece, row, col) ou None."""
    return get_best_move(game, color, depth=depth, time_limit=time_limit)


def _choose(engine, depth, limit, use_book, tt):
    if use_book:
        import book
        m = book.pick(engine)
        if m is not None:
            return m
    import parallel
    workers = parallel.configured_workers()
    if workers > 1 and depth >= parallel.MIN_DEPTH:
        m, _score = parallel.best_move_parallel(engine, depth, limit, workers)
        return m
    if tt is not None:
        engine.tt = tt
    m, _score = engine.best_move(depth, limit, keep_tt=tt is not None)
    return m


def _to_board_move(game, m):
    if m is None:
        return None
    f, t = m & 63, (m >> 6) & 63
    piece = game.board.board[f >> 3][f & 7]
    if piece == 0:
        return None
    return piece, t >> 3, t & 7


class AsyncSearch:
    """
    Recherche du meilleur coup dans un thread, sans bloquer la boucle d'affichage.

    La position est copiée (liste de 64 entiers) AVANT le lancement du thread : le thread ne
    touche jamais aux objets Pygame. Utilisation :
        s = AsyncSearch(game, color, depth)         # démarre
        ...
        if s.done:                                  # à tester à chaque image
            res = s.resolve(game)                   # (piece, row, col) ou None
    """

    def __init__(self, game, color, depth, time_limit="default", use_book=False, tt=None):
        from engine import Engine
        self._engine = Engine.from_game(game, color)
        self._depth = depth
        self._limit = SAFETY_SECONDS if time_limit == "default" else time_limit
        self._use_book = use_book
        self._tt = tt
        self._move = None
        self.done = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self._move = _choose(self._engine, self._depth, self._limit, self._use_book, self._tt)
        except Exception:          # une erreur de recherche ne doit jamais figer le jeu
            logger.exception("échec de la recherche IA (profondeur %s)", self._depth)
            self._move = None
        finally:
            self.done = True

    def resolve(self, game):
        """Convertit le coup trouvé en (piece, row, col) sur le plateau actuel, ou None."""
        return _to_board_move(game, self._move)
