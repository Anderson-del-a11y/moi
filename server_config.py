"""
server_config.py — Adresse du serveur officiel (la même pour tous les joueurs)
===============================================================================
Modifiez UNIQUEMENT les deux lignes SERVER_HOST / SERVER_PORT ci-dessous
avec l'adresse publique de votre serveur hébergé (voir DEPLOIEMENT.md),
puis reconstruisez le .exe / .apk.

Pour les tests en local, on peut surcharger sans rien modifier :
    set CHESS_SERVER_HOST=127.0.0.1     (Windows)
    export CHESS_SERVER_HOST=127.0.0.1  (Linux / macOS)
    set CHESS_SERVER_PORT=5555

Connexion chiffrée (TLS) — voir DEPLOIEMENT.md :
    USE_TLS = True      (ou variable CHESS_TLS=1)   le client parle TLS avec le serveur
    TLS_VERIFY = True   le certificat du serveur est vérifié (à laisser à True !)
    TLS_CA_FILE         fichier .pem d'une autorité / d'un certificat auto-signé de confiance
                        (variable CHESS_TLS_CA) ; vide = autorités du système
    CHESS_TLS_VERIFY=0  désactive la vérification (tests uniquement, jamais en production)
"""
import os

SERVER_HOST = "echecs.example.com"   # ← À REMPLACER : nom de domaine ou IP publique du serveur
SERVER_PORT = 5555                   # ← À REMPLACER si votre hébergeur impose un autre port


USE_TLS = False        # ← passer à True si votre serveur est configuré en TLS (CHESS_TLS_CERT/KEY)
TLS_VERIFY = True      # vérification du certificat : ne la désactivez pas en production
TLS_CA_FILE = ""       # certificat / autorité de confiance personnalisé (auto-signé…), sinon vide


def _flag(name, default):
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "oui", "on")


def get_tls():
    """Retourne (use_tls, verify, cafile) en tenant compte des variables d'environnement."""
    return (_flag("CHESS_TLS", USE_TLS), _flag("CHESS_TLS_VERIFY", TLS_VERIFY),
            os.environ.get("CHESS_TLS_CA", TLS_CA_FILE).strip())


def get_server():
    """Retourne (host, port) en tenant compte des variables d'environnement."""
    host = os.environ.get("CHESS_SERVER_HOST", SERVER_HOST).strip()
    try:
        port = int(os.environ.get("CHESS_SERVER_PORT", SERVER_PORT))
    except ValueError:
        port = SERVER_PORT
    return host, port
