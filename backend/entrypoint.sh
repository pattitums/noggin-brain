#!/bin/sh
# Starts the backend. It installs extra plugins' packages, then runs Noggin as an ordinary user
# (PUID:PGID, default 1000:1000) instead of root, so a bug or a bad plugin can't take over the
# container. Files in the data volume and the backups folder are handed to that user once.
# If the notes library isn't writable by that user, Noggin keeps running as root and says how
# to fix it: set PUID and PGID in .env to the owner of NOTES_LIBRARY_PATH (run `id -u` and `id -g`).
# RUN_AS_ROOT=true in .env keeps the old behaviour.
set -e

# Extra plugins (extra-plugins/<id>/, mounted at /extra-plugins) may bring a requirements.txt;
# it is installed at start, so adding one needs a restart, not a rebuild.
for r in /extra-plugins/*/requirements.txt; do
  [ -f "$r" ] && pip install --no-cache-dir -q -r "$r"
done

set -- uvicorn app.main:app --host 0.0.0.0 --port 8000

if [ "$(id -u)" != "0" ] || [ "${RUN_AS_ROOT:-false}" = "true" ]; then
  exec "$@"
fi

uid="${PUID:-1000}"
gid="${PGID:-1000}"
data="${DATA_DIR:-/data}"
as_user() { setpriv --reuid="$uid" --regid="$gid" --clear-groups "$@"; }

for d in "$data" /backups; do
  [ -d "$d" ] || continue
  # Only when something in it isn't the user's yet (the first start after updating), so it stays quick.
  if [ -n "$(find "$d" ! -user "$uid" -print -quit 2>/dev/null)" ]; then
    chown -R "$uid:$gid" "$d" 2>/dev/null || echo "Noggin: couldn't hand $d to user $uid:$gid" >&2
  fi
done

if [ -d /library ]; then
  blocked=""
  as_user test -w /library || blocked="/library"
  if [ -z "$blocked" ]; then
    # A few notes too, in case the folder is writable but the files aren't.
    blocked=$(find /library -maxdepth 4 -name '*.md' 2>/dev/null | head -n 20 | while IFS= read -r f; do
      as_user test -w "$f" || { echo "$f"; break; }
    done)
  fi
  if [ -n "$blocked" ]; then
    echo "Noggin: user $uid:$gid can't write to the notes library ($blocked), so the backend runs as root for now." >&2
    echo "Noggin: set PUID and PGID in .env to the owner of NOTES_LIBRARY_PATH (id -u, id -g), then docker compose up -d." >&2
    exec "$@"
  fi
fi

export HOME="$data/.home"
mkdir -p "$HOME" && chown "$uid:$gid" "$HOME"
exec setpriv --reuid="$uid" --regid="$gid" --clear-groups "$@"
