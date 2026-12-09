# -*- coding: utf-8 -*-
"""
notation.py — SAN et PGN (sans Pygame : utilisable aussi par le serveur et les outils).

    san(engine, move)                     « Nf3 », « exd5 », « O-O », « e8=Q+ », « Qh7# »
    pgn(moves, headers, result, start_fen) texte PGN complet à partir d'une liste de coups (ints Engine)
    moves_from_squares(entries, start_fen) convertit l'historique du jeu en coups Engine
"""
import datetime

from engine import Engine, K, P, PROMO_PIECE, sq_name, START_FEN

_LETTER = {2: "N", 3: "B", 4: "R", 5: "Q", 6: "K"}
_PROMO_LETTER = {1: "Q", 2: "R", 3: "B", 4: "N"}


def san(e, m):
    """Notation algébrique standard du coup `m` JOUÉ DEPUIS la position de `e` (e n'est pas modifié)."""
    f, t, pr = m & 63, (m >> 6) & 63, m >> 12
    piece = abs(e.b[f])
    if piece == K and abs(t - f) == 2:
        text = "O-O" if t > f else "O-O-O"
    else:
        capture = e.b[t] != 0 or (piece == P and (f & 7) != (t & 7))
        if piece == P:
            text = (sq_name(f)[0] + "x" if capture else "") + sq_name(t)
        else:
            text = _LETTER[piece]
            rivals = [x for x in e.legal_moves()
                      if x != m and ((x >> 6) & 63) == t and abs(e.b[x & 63]) == piece]
            if rivals:
                same_file = any((x & 7) == (f & 7) for x in (r & 63 for r in rivals))
                same_rank = any((x >> 3) == (f >> 3) for x in (r & 63 for r in rivals))
                if not same_file:
                    text += sq_name(f)[0]
                elif not same_rank:
                    text += sq_name(f)[1]
                else:
                    text += sq_name(f)
            text += ("x" if capture else "") + sq_name(t)
        if pr:
            text += "=" + _PROMO_LETTER[pr]
    e.push(m)
    try:
        if e.in_check():
            text += "#" if not e.legal_moves() else "+"
    finally:
        e.pop()
    return text


def moves_from_squares(entries, start_fen=START_FEN):
    """Convertit [{"from":(r,c),"to":(r,c),"promo":"Queen"|None}, ...] en coups Engine.
    S'arrête au premier coup illégal et renvoie (coups, engine_final)."""
    e = Engine.from_fen(start_fen)
    out = []
    for ent in entries:
        (fr, fc), (tr, tc) = ent["from"], ent["to"]
        uci = sq_name(fr * 8 + fc) + sq_name(tr * 8 + tc)
        promo = ent.get("promo")
        if promo:
            uci += {"Queen": "q", "Rook": "r", "Bishop": "b", "Knight": "n"}.get(promo, "q")
        m = e.parse_uci(uci)
        if m is None:
            break
        out.append(m)
        e.push(m)
    return out, e


def result_of(e):
    """'1-0', '0-1', '1/2-1/2' ou '*' pour la position de `e`."""
    if e.legal_moves():
        return "*"
    if e.in_check():
        return "0-1" if e.side > 0 else "1-0"
    return "1/2-1/2"


def pgn(moves, headers=None, result=None, start_fen=START_FEN):
    """Texte PGN. `result` : '1-0', '0-1', '1/2-1/2', '*' (None : déduit de la position finale)."""
    e = Engine.from_fen(start_fen)
    fen_parts = start_fen.split()
    number = int(fen_parts[5]) if len(fen_parts) > 5 and fen_parts[5].isdigit() else 1
    tokens, first = [], True
    for m in moves:
        if e.side > 0:
            tokens.append("%d." % number)
        elif first:
            tokens.append("%d..." % number)
        first = False
        tokens.append(san(e, m))
        if e.side < 0:
            number += 1
        e.push(m)
    if result is None:
        result = result_of(e)
    h = {"Event": "Partie amicale", "Site": "Jeu d'échecs", "Date": datetime.date.today().strftime("%Y.%m.%d"),
         "Round": "-", "White": "Blanc", "Black": "Noir"}
    h.update(headers or {})
    h["Result"] = result
    if start_fen != START_FEN:
        h["SetUp"], h["FEN"] = "1", start_fen
    order = ["Event", "Site", "Date", "Round", "White", "Black", "Result"]
    keys = order + [k for k in h if k not in order]
    lines = ['[%s "%s"]' % (k, str(h[k]).replace("\\", "\\\\").replace('"', '\\"')) for k in keys]
    text, line = [], ""
    for tok in tokens + [result]:
        if line and len(line) + 1 + len(tok) > 80:
            text.append(line)
            line = tok
        else:
            line = (line + " " + tok) if line else tok
    text.append(line)
    return "\n".join(lines) + "\n\n" + "\n".join(text) + "\n"
