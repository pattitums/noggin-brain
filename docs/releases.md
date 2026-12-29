# Releases and updates

Noggin gets one release a month. Each release closes the month's changes into a numbered version with its own changelog, docs that match it, a git tag and ready-built images. You choose whether to follow the releases (stable) or the newest code on `main` (edge).

## Versions

Versions are `YEAR.MONTH.PATCH`: the release made in January 2027 is **2027.1.0**, and a fix released after it in the same month is **2027.1.1**. The git tag is the version with a `v` in front (`v2027.1.0`). The dashboard shows the version it was built from under **More** on a phone and at the bottom of the status panel on a computer (for example "Noggin 2027.1.0, built Jan 1, 9:00 AM"), and `/health` returns it as `version`.

A build from `main` shows the last release it came after, plus its build time.

## Channels

| Channel | What you get | How to update |
|---|---|---|
| **Stable** (recommended) | The newest monthly release, tested and with its changelog | `scripts/update.sh` |
| **A pinned release** | One release, until you choose to move | `scripts/update.sh v2027.1.0` |
| **Edge** | Every change as soon as it's merged into `main` | `scripts/update.sh main` |

`scripts/update.sh --check` says which one you're on and what's newer, without changing anything.

### Update from source (the default)

```sh
cd noggin-brain           # the folder you cloned
scripts/update.sh        # fetch, switch to the newest release, rebuild
```

The script stops if you changed tracked files (keep your own settings in `.env` and `docker-compose.override.yml`, which it never touches). After switching, it prints the release's **Before you update** steps, if it has any, and asks before it rebuilds. Your data stays in the `kms-data` volume.

A release is a tag, so `git status` says "HEAD detached at v2027.1.0" afterwards. That's expected. `scripts/update.sh main` goes back to following `main`.

### Using images

Every release is also built as two images for Intel/AMD and ARM (Apple silicon, Raspberry Pi), so you don't have to build on your own computer:

```
ghcr.io/pattitums/noggin-brain-backend:<tag>
ghcr.io/pattitums/noggin-brain-dashboard:<tag>
```

`<tag>` is `stable` (the newest release), a month such as `2027.1` (the newest release that month, fixes included) or one release such as `2027.1.0`. To use them, add to `.env`:

```sh
COMPOSE_FILE=docker-compose.yml:docker-compose.images.yml
KMS_IMAGE_TAG=stable
```

Then update with:

```sh
git pull                 # keeps docker-compose.yml itself current
docker compose pull && docker compose up -d
```

These are the public repository's images. The private development repository builds its own under its name (`KMS_IMAGES=ghcr.io/<owner>/<repo>`). While a repository is private, its images are too: sign in once with `docker login ghcr.io` (your GitHub user name, and a token with `read:packages` as the password). A fork's images are under its own name: set `KMS_IMAGES=ghcr.io/<owner>/<repo>`. The dashboard image has no extra plugins in it, so if you use one with a dashboard tab (docs/plugins.md, "Extra plugins"), build from source instead.

### Going back

`scripts/update.sh v2026.12.0` (or `KMS_IMAGE_TAG=2026.12.0`) puts the previous release back. Data changes made by the newer version stay, so if a release's notes say it changes stored data, restore the backup from before the update too (docs/setup.md, "Backups").

## What's in a release

- **CHANGELOG.md**: everything under **Unreleased** moves into a section for the version, with the date. A **Before you update** list comes first when you need to do something, such as a setting that was renamed.
- **Docs swept**: docs/setup.md, README and docs/features.md (features), docs/api.md (routes), `.env.example`, docs/plugins.md and docs/design.md describe the release as it is.
- **A GitHub release** with the changelog as its notes, and the tag.
- **Images** tagged with the version, the month and `stable`.

## Making a release

Releases are prepared at the start of each month, and a scheduled Claude task can do the preparing (see below). By hand, or with any coding agent following [.agents/skills/release/SKILL.md](../.agents/skills/release/SKILL.md):

1. Branch from the newest `main`.
2. `python3 scripts/kms_release.py prepare` closes **Unreleased** into this month's version (`next` prints it first) and sets the version in `backend/app/core/version.py` and `dashboard/package.json`.
3. Read the new section. Start it with a short introduction, add **Before you update** for anything the owner must do, merge duplicate entries, and drop lines that only matter to developers.
4. Sweep the docs against the code (the checklist is in the skill).
5. Run the checks: `python3 scripts/kms_plugins.py check`, `python3 scripts/kms_release.py check`, `pytest` in `backend/`, `npm run build` in `dashboard/`.
6. Open a pull request named "Release 2027.1.0".

**Merging that pull request is the release.** `.github/workflows/release.yml` sees the new version on `main`, runs the checks again, builds and pushes the images, and publishes the GitHub release, which creates the tag. If it fails part-way, fix the cause and run it again from Actions > Release > Run workflow.

A fix that can't wait for next month goes the same way with the next patch number: `prepare 2027.1.1`.

## The public repository

Development can happen in a private repository while a public one carries only the releases. Each release reaches the public repository as one commit named "Noggin 2027.1.0" with that release's files, authored by GitHub Actions, so the private history, pull requests and commit authors stay private. The public repository runs the same release workflow, so it gets its own GitHub release, tag and images.

To turn it on, in the private repository's **Settings > Secrets and variables > Actions**:

1. Add the variable `PUBLIC_REPO`, such as `owner/noggin-brain`.
2. Add the secret `PUBLIC_REPO_TOKEN`: a fine-grained token with **Contents: read and write** and **Workflows: read and write** on the public repository only.

The next release is pushed there.

**After the first public release, make the images public.** GitHub keeps new container images private, even in a public repository, so nobody else can download them until you change that. Do this once for each of the two images:

1. On GitHub, open your profile > **Packages** > `noggin-brain-backend` > **Package settings**.
2. Under **Danger Zone**, choose **Change visibility** > **Public** and type the name to confirm. GitHub doesn't let you make it private again.
3. Do the same for `noggin-brain-dashboard`.

The release workflow in a public repository checks this at the end. If an image can't be downloaded without signing in, the run shows a warning with a link to that image's settings.

Pull requests people open on the public repository are brought into the private one by hand (`git fetch <public> pull/<n>/head` and cherry-pick), and ship in the next release.

## For plugin authors

A release can change the plugin contract (docs/plugins.md). Such changes are listed under **Changed** with what to do, and under **Before you update** when an existing plugin stops working without the change. Extra plugins can say which Noggin release they need in their README.
