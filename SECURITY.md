# Security

Noggin holds your notes, money, calendar and the keys to the services it connects to, so security problems matter. Thanks for helping keep it safe.

## Report a problem privately

**Please don't open a public issue or discussion for a security problem.**

Use GitHub's private report instead: go to the repository's **Security** tab and choose **Report a vulnerability** ([direct link](https://github.com/pattitums/noggin-brain/security/advisories/new)). Only the maintainers see it.

Tell us:

- what an attacker could do, and what they need first (for example, access to the same network, or the API token);
- the steps to show it, or a small proof of concept;
- Noggin version (Status in the dashboard's sidebar) and how it runs (Docker, a VPS, without Docker).

Leave out your own tokens, keys and personal data. Made-up values are enough.

## What happens next

You'll hear back within 7 days. Once the problem is confirmed, it's fixed in a release and published as a GitHub security advisory, with credit to you unless you'd rather not.

## Supported versions

Fixes go into the latest release. Update with `git pull` and `docker compose up -d --build`.

## Worth knowing

- Noggin is built to run for one person on their own machine or server. Set `API_TOKEN` before it can be reached from anywhere but your own computer (see docs/remote-access.md).
- Plugins in `extra-plugins/` run with the backend's full access. Only add ones you trust.
- Problems in a service Noggin connects to (Notion, Google, Todoist and others) go to that service.
