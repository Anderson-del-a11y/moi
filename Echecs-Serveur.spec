# -*- mode: python ; coding: utf-8 -*-
# ============================================================
#  Echecs-Serveur.spec — Exécutable du serveur LAN
#
#  Usage :
#      pyinstaller Echecs-Serveur.spec
# ============================================================

import os

PROJECT_DIR = os.path.dirname(os.path.abspath(SPEC))

block_cipher = None

a = Analysis(
    [os.path.join(PROJECT_DIR, 'server.py')],
    pathex=[PROJECT_DIR],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['pygame'],   # pas besoin de pygame pour le serveur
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
    name='Echecs-Serveur',
    debug=False,
    strip=False,
    upx=True,
    runtime_tmpdir=None,
    console=True,   # fenêtre terminal visible (pour voir les logs de connexion)
    target_arch=None,
)
