#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
if [[ "$PWD" != "$HOME/Librotheca" ]]; then
    echo "La unidad espera el proyecto en $HOME/Librotheca" >&2
    exit 1
fi

if [[ ! -e data/library.db ]]; then
    if [[ -n "$(find data -type f -print -quit 2>/dev/null || true)" ]]; then
        echo "Hay datos previos sin library.db. Revisa la copia antes de inicializar." >&2
        exit 1
    fi
    PYTHONPATH=app /usr/bin/python3 -c 'from users import init_empty_library_db; init_empty_library_db("data/library.db")'
fi

mkdir -p "$HOME/.config/systemd/user"
install -m 644 deploy/librotheca.service "$HOME/.config/systemd/user/"
loginctl enable-linger "$(id -un)"
systemctl --user daemon-reload
systemctl --user enable --now librotheca.service
