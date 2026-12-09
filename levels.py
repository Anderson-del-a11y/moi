# -*- coding: utf-8 -*-
"""
Niveaux du mode Aventure : 640 niveaux répartis en 32 mondes de 20 niveaux.
Les 19 premiers niveaux de chaque monde : « gagnez en 15 coups maximum ».
Le 20e niveau de chaque monde est un BOSS, une partie complète (niveaux 20, 40, 60 ... 640).

Les niveaux eux-mêmes sont dans levels_data.py (fichier généré par tools/build_levels.py).
Chaque niveau est un dictionnaire :
  type   : "win"     -> battre l'IA (échec et mat) en `limit` coups maximum (15) depuis une
                        position de départ avantageuse  [type utilisé par les niveaux normaux]
           "mate"    -> mat forcé en N coups (puzzle, l'IA se défend)
           "capture" -> capturer `target` pièces adverses en `limit` coups
           "duel"    -> mettre l'IA échec et mat en `limit` coups depuis une position avantageuse
           "boss"    -> partie complète contre l'IA, mat en `limit` coups
                        (fen = None : position de départ ; sinon l'IA part avec un handicap)
  fen    : placement des pièces (format FEN, 1er champ) ; None = position de départ
  limit  : nombre maximum de coups du joueur (les Blancs)
  depth  : profondeur de l'IA (1-2 = facile / moyen, 3 = difficile, 4 = très difficile, 5 = experte)
  tip    : astuce affichée avant le niveau

Le joueur joue toujours les Blancs (en bas de l'écran).
Tous les niveaux sont vérifiés avec le vrai moteur (tools/verify_levels.py).
"""
from levels_data import LEVELS

# Incrémenter quand la liste change : les étoiles d'une ancienne sauvegarde sont alors ignorées.
LEVELS_VERSION = 2

LEVELS_PER_WORLD = 20

_WORLD_NAMES = [
    "Les bases", "Premiers pas", "Réfléchir en avance", "Les tours en action",
    "La Dame en majesté", "Cavaliers et fous", "Le filet se resserre", "Tactiques de base",
    "Sacrifices", "Le duel des rois", "Chasse aux pièces", "Mats élégants",
    "L'art de l'attaque", "Maîtrise", "L'élite", "Le Grand Maître",
    # mondes 17 à 32 : IA de profondeur 3 (17-24), 4 (25-30) puis 5 (31-32)
    "Les Tours jumelles", "L'Aube des Maîtres", "Zugzwang", "Le Gambit royal",
    "Les Diagonales", "Le Grand Roque", "Le Sacrifice parfait", "Nuit sans lune",
    "Le Grand Tournoi", "Fourchettes en cascade", "L'Étau d'acier", "La Tempête",
    "L'Éclipse", "Le Dernier Rempart", "L'Empereur", "Le Roi des Rois",
]

# (index du premier niveau, nom du monde)
WORLDS = [(i * LEVELS_PER_WORLD, name) for i, name in enumerate(_WORLD_NAMES)]

assert len(LEVELS) == len(WORLDS) * LEVELS_PER_WORLD
