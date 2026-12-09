# Héberger le serveur en ligne (une seule adresse pour tous)

Le jeu utilise du **TCP brut** (pas du HTTP) : il faut un hébergeur qui expose un port TCP.
Render, Heroku, Vercel, etc. (HTTP uniquement) ne conviennent **pas**.

> Le serveur se compose de **trois fichiers** : `server.py`, `server_store.py` (base SQLite) et `rules.py` (validation des coups). Copiez-les ensemble.

## Option A — VPS (le plus simple et le plus stable)
N'importe quel VPS Linux (Contabo, Hetzner, OVH, Oracle Cloud gratuit…) :
```bash
sudo apt install -y python3
scp server.py rules.py user@IP_DU_VPS:~/
ssh user@IP_DU_VPS
sudo ufw allow 5555/tcp            # ouvrir le port (et dans le pare-feu du fournisseur)
nohup python3 server.py &          # ou service systemd ci-dessous
```
Service systemd (redémarrage automatique) — `/etc/systemd/system/echecs.service` :
```ini
[Unit]
Description=Serveur Echecs
After=network.target
[Service]
WorkingDirectory=/home/USER
ExecStart=/usr/bin/python3 server.py
Restart=always
[Install]
WantedBy=multi-user.target
```
`sudo systemctl enable --now echecs`

Adresse à utiliser : l'IP publique du VPS (ou un nom de domaine pointant dessus), port 5555.

## Option B — Fly.io (TCP supporté)
```bash
fly launch --no-deploy      # garde le fly.toml fourni
fly deploy
```
Adresse : `<nom-app>.fly.dev`, port 5555.

## Option C — Docker
```bash
docker build -t echecs-serveur .
docker run -d --restart=always -p 5555:5555 -v echecs-data:/data -e CHESS_DB=/data/chess_server.db echecs-serveur
```

## Brancher le client
1. Ouvrir **`server_config.py`** et remplacer `SERVER_HOST` (et `SERVER_PORT` si besoin).
2. Reconstruire le `.exe` (`build_windows.bat`) et l'`.apk` (Buildozer).
3. Tous les joueurs se connectent alors automatiquement au même serveur : ils ne saisissent que leur pseudo.

## Vérifier
Depuis n'importe quel PC : `python -c "import socket;socket.create_connection(('VOTRE_HOTE',5555),5);print('OK')"`

## TLS (connexion chiffrée) — recommandé avant tout hébergement public
Serveur : fournir un certificat et sa clé (Let's Encrypt, par ex.) :
```bash
CHESS_TLS_CERT=/etc/letsencrypt/live/mon.domaine/fullchain.pem \
CHESS_TLS_KEY=/etc/letsencrypt/live/mon.domaine/privkey.pem  python server.py
```
Quand TLS est actif, le clair est refusé (sauf `CHESS_ALLOW_PLAINTEXT=1`). Client : dans `server_config.py`
mettre `USE_TLS = True` (ou `CHESS_TLS=1`) ; le certificat est vérifié. Certificat auto-signé :
`CHESS_TLS_CA=/chemin/cert.pem`. `CHESS_TLS_VERIFY=0` est réservé aux tests.

## Variables d'environnement du serveur
| Variable | Défaut | Rôle |
|---|---|---|
| `CHESS_DB` | `chess_server.db` | Fichier SQLite (joueurs, Elo, tournois) — **à placer sur un volume persistant** |
| `CHESS_SECRET` | généré et conservé dans la base | Clé de signature des jetons (à fixer si plusieurs instances) |
| `CHESS_TLS_CERT` / `CHESS_TLS_KEY` | — | Active TLS |
| `CHESS_ALLOW_PLAINTEXT` | 0 si TLS, 1 sinon | Accepter aussi les connexions non chiffrées |
| `CHESS_GRACE` | 45 | Délai (s) pour se reconnecter en pleine partie |
| `CHESS_RESTORE_GRACE` | 120 | Délai (s) laissé aux inscrits d'un tournoi restauré |
| `CHESS_TOKEN_TTL` | 2592000 (30 j) | Durée de vie d'un jeton |
| `CHESS_ALLOW_LEGACY` | 1 | Accepter les anciens clients (sans jeton) |
| `CHESS_STRICT_NAMES` | 0 | Pseudo déjà classé : jeton obligatoire |
| `CHESS_RATE_BURST` / `CHESS_RATE_PER_SEC` / `CHESS_RATE_KICK` | 60 / 30 / 200 | Limitation de débit |
| `CHESS_MAX_CONN_PER_IP` | 50 | Connexions simultanées par adresse |
| `CHESS_LOG_LEVEL` | INFO | Niveau des journaux |

Pour un hébergement public : activer TLS, passer `CHESS_ALLOW_LEGACY=0` quand tous les clients sont à jour.
