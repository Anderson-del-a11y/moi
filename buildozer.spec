[app]
title = Echecs
package.name = echecs
package.domain = cm.iutdouala
source.dir = .
source.include_exts = py,png
source.include_patterns = chess_images/*
source.exclude_dirs = tests,tools,.git,.venv,venv,build,dist,__pycache__
source.exclude_patterns = *.spec
version = 1.0
requirements = python3,pygame,certifi,openssl
orientation = landscape
fullscreen = 1
android.permissions = INTERNET
android.api = 33
android.minapi = 24
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
p4a.bootstrap = sdl2
p4a.branch = v2023.09.16

[buildozer]
log_level = 2
warn_on_root = 1
