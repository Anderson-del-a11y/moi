# -*- coding: utf-8 -*-
"""
parallel.py — Recherche multi-cœurs (optionnelle) : les coups de la racine sont répartis entre
plusieurs processus, chacun cherche son lot à la profondeur demandée ; on garde le meilleur score.

Activation : variable d'environnement CHESS_WORKERS = nombre de processus (ou « auto » = cœurs / 2,
plafonné à 4). Par défaut : désactivé (1), car Android et certains exécutables gelés gèrent mal les
sous-processus. Utile surtout aux profondeurs ≥ 4 (« Difficile », « Expert »). Chaque processus a sa
propre table de transposition : la table partagée de la partie n'est pas utilisée dans ce mode.

Le résultat est le même que la recherche en série (mêmes scores) ; en cas d'égalité, le coup le
mieux classé à la racine est conservé.
"""
import logging
import multiprocessing
import os
import atexit
from concurrent.futures import ProcessPoolExecutor

logger = logging.getLogger(__name__)

MIN_DEPTH = 4
_pool = None
_pool_size = 0


def configured_workers():
    raw = os.environ.get("CHESS_WORKERS", "1").strip().lower()
    if raw == "auto":
        return max(1, min(4, (os.cpu_count() or 2) // 2))
    try:
        return max(1, min(16, int(raw)))
    except ValueError:
        logger.warning("CHESS_WORKERS=%r invalide : recherche en série", raw)
        return 1


def _worker(fen, depth, limit, moves):
    from engine import Engine
    e = Engine.from_fen(fen)
    return e.best_move(depth, limit, root_moves=moves)


def _get_pool(n):
    global _pool, _pool_size
    if _pool is None or _pool_size != n:
        shutdown()
        _pool = ProcessPoolExecutor(max_workers=n, mp_context=multiprocessing.get_context("spawn"))
        _pool_size = n
    return _pool


def shutdown():
    global _pool, _pool_size
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
    _pool, _pool_size = None, 0


atexit.register(shutdown)


def best_move_parallel(engine, depth, limit, workers):
    """Comme engine.best_move(depth, limit) mais sur `workers` processus.
    Retourne (coup, score) ; retombe sur la recherche en série si le parallèle est impossible."""
    root = engine.root_moves()
    workers = min(workers, len(root))
    if workers < 2 or depth < MIN_DEPTH:
        return engine.best_move(depth, limit)
    fen = engine.to_fen()
    chunks = [root[i::workers] for i in range(workers)]
    try:
        pool = _get_pool(workers)
        futures = [pool.submit(_worker, fen, depth, limit, c) for c in chunks]
        wait = (limit or 120) + 15
        results = [f.result(timeout=wait) for f in futures]
    except Exception:                      # pool cassé, délai dépassé… : on ne fige jamais le jeu
        logger.exception("recherche parallèle impossible : repli sur la recherche en série")
        shutdown()
        return engine.best_move(depth, limit)
    order = {m: i for i, m in enumerate(root)}
    best = max(((score, -order.get(m, 0), m) for m, score in results if m is not None), default=None)
    if best is None:
        return engine.best_move(depth, limit)
    return best[2], best[0]
