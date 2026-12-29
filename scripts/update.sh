#!/bin/sh
# Update Noggin to a release, or to the newest code on main, and rebuild it.
#
#   scripts/update.sh            # the newest release (the stable channel)
#   scripts/update.sh v2027.1.0  # one release, to pin it or to go back to it
#   scripts/update.sh main       # the newest code on main (the edge channel)
#   scripts/update.sh --check    # say what's installed and what's newer, change nothing
#
# Run it from anywhere inside the Noggin folder. Your data stays in the kms-data volume and .env.
# With release images (COMPOSE_FILE includes docker-compose.images.yml) use
# `docker compose pull && docker compose up -d` instead. See docs/releases.md.
set -eu

cd "$(git rev-parse --show-toplevel)"

target="${1:-stable}"

git fetch --quiet --tags origin
git fetch --quiet origin main

latest=$(git tag -l 'v*' --sort=-v:refname | head -n 1)
now=$(git describe --tags --always 2>/dev/null || echo unknown)
branch=$(git symbolic-ref --quiet --short HEAD || echo "")

if [ "$target" = "--check" ]; then
  echo "Installed: $now${branch:+ (on $branch)}"
  echo "Newest release: ${latest:-none yet}"
  echo "Newest on main: $(git describe --tags --always origin/main)"
  exit 0
fi

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "You have changes to tracked files here (git status shows them)."
  echo "Commit or stash them first, or keep your own settings in .env and docker-compose.override.yml."
  exit 1
fi

case "$target" in
  stable)
    if [ -z "$latest" ]; then
      echo "There is no release yet. Run 'scripts/update.sh main' for the newest code."
      exit 1
    fi
    ref="$latest" ;;
  main)
    ref="main" ;;
  v*)
    git rev-parse -q --verify "refs/tags/$target" >/dev/null || { echo "No release called $target. Releases: $(git tag -l 'v*' --sort=-v:refname | head -n 5 | tr '\n' ' ')"; exit 1; }
    ref="$target" ;;
  *)
    echo "Usage: scripts/update.sh [stable | main | vYEAR.MONTH.PATCH | --check]"; exit 1 ;;
esac

if [ "$ref" = "main" ]; then
  git checkout --quiet main
  git merge --quiet --ff-only origin/main
else
  # A release is a tag, so the folder is on that tag ("detached HEAD"); that's expected.
  git -c advice.detachedHead=false checkout --quiet "$ref"
fi

echo "Now on $(git describe --tags --always) (was $now)."
if [ "$ref" != "main" ]; then
  echo "What's new: python3 scripts/kms_release.py notes $ref   (or the GitHub release page)"
  # Steps the release asks of you (renamed settings and the like) come before the rebuild.
  before=$(python3 scripts/kms_release.py notes "$ref" 2>/dev/null \
    | awk '/^### /{on = ($0 ~ /^### Before you update/)} on' || true)
  if [ -n "$before" ]; then
    echo
    echo "$before"
    echo
    if [ -t 0 ]; then
      printf "Rebuild now? [Y/n] "
      read -r answer
      case "$answer" in n*|N*) echo "Not rebuilt. Run 'docker compose up -d --build' when ready."; exit 0 ;; esac
    fi
  fi
fi

docker compose up -d --build
