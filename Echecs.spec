# -*- mode: python ; coding: utf-8 -*-
# ============================================================
#  Echecs.spec — PyInstaller spec pour le jeu d'échecs
#  Généré pour un exécutable --onefile sans fenêtre terminal
#
#  Usage :
#      pyinstaller Echecs.spec
#
#  L'exécutable final se trouve dans :  dist/Echecs  (Linux/macOS)
#                                  ou : dist/Echecs.exe  (Windows)
# ============================================================

import os

# Dossier où se trouve ce fichier .spec (= dossier du projet)
PROJECT_DIR = os.path.dirname(os.path.abspath(SPEC))

block_cipher = None

a = Analysis(
    # Point d'entrée principal
    [os.path.join(PROJECT_DIR, 'main.py')],

    pathex=[PROJECT_DIR],

    binaries=[],

    # ── Assets à embarquer ──────────────────────────────────────────
    # Format : (chemin_source, dossier_destination_dans_l_exe)
    datas=[
        # Images des pièces
        (os.path.join(PROJECT_DIR, 'chess_images'), 'chess_images'),
    ],

    hiddenimports=[
        'pygame',
        'pygame.font',
        'pygame.image',
        'pygame.mixer',
        'adventure',
        'engine',
        'levels_data',
        'levels',
        'online',
        'ui',
        'network',
        'game_view',
        'game_rules',
        'game_io',
        'book',
        'notation',
        'parallel',
        'server',
        'server_store',
        'rules',
    ],

    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='Echecs',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,             # compresse l'exe (nécessite UPX installé, sinon ignoré)
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,        # pas de fenêtre terminal noire
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # icon='chess_images/icon.ico',  # décommenter si tu as une icône .ico (Windows) ou .icns (macOS)
)
