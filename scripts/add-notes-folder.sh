#!/bin/sh
# [plugin: notes] Part of the notes plugin; removed with it.
# You usually don't need this script. Set NOTES_LIBRARY_PATH in .env to the folder that
# holds your notes (such as your iCloud Obsidian folder), run docker compose up -d, and
# pick notes folders in the dashboard: Notes > Folders.
#
# This mounts one folder that is outside that library, as its own notes folder:
#   scripts/add-notes-folder.sh "/Users/me/Notes/My Podcast" Podcast
#   scripts/add-notes-folder.sh --work "/Users/me/Work notes" Work   # for the Work space
# Then: docker compose up -d
set -e
cd "$(dirname "$0")/.."
base="/notes"
case "$1" in
  --library)
    echo "The library is set in .env now. Add this line, then run docker compose up -d:" >&2
    echo "  NOTES_LIBRARY_PATH=\"${2:-/path/to/folder}\"" >&2
    exit 1 ;;
  --work) base="/notes-work"; shift ;;
esac
src="$1"; name="$2"
if [ -z "$src" ]; then echo "usage: $0 [--work] /absolute/path/to/folder [Name]" >&2; exit 1; fi
case "$src" in /*) ;; *) echo "Use an absolute path (no ~): $src" >&2; exit 1 ;; esac
if [ ! -d "$src" ]; then echo "Not a folder: $src" >&2; exit 1; fi
[ -n "$name" ] || name=$(basename "$src" | tr -d ' ')
case "$name" in */*|.*) echo "Bad name: $name" >&2; exit 1 ;; esac
target="$base/$name"
f=docker-compose.override.yml
if [ ! -f "$f" ]; then
  printf 'services:\n  backend:\n    volumes:\n' > "$f"
fi
if grep -q "target: \"$target\"" "$f"; then echo "$target is already in $f" >&2; exit 1; fi
esc=$(printf '%s' "$src" | sed 's/\\/\\\\/g; s/"/\\"/g')
printf '      - type: bind\n        source: "%s"\n        target: "%s"\n' "$esc" "$target" >> "$f"
echo "Added $target -> $src"
echo "Now run: docker compose up -d"
