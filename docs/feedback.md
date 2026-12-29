# Feedback

How people who run Noggin tell you what's broken, what they'd like and what they made, and how to set that up on GitHub. It's written for the maintainer of this repository and for anyone who publishes a fork.

## Where each kind of feedback goes

| Kind | Where | Template |
|---|---|---|
| Something isn't working | Issues | `.github/ISSUE_TEMPLATE/bug_report.yml` |
| A clear feature request | Issues | `.github/ISSUE_TEMPLATE/feature_request.yml` |
| A question | Discussions, Q&A | `.github/DISCUSSION_TEMPLATE/q-a.yml` |
| A loose idea | Discussions, Ideas | `.github/DISCUSSION_TEMPLATE/ideas.yml` |
| A setup, routine or plugin to share | Discussions, Show and tell | `.github/DISCUSSION_TEMPLATE/show-and-tell.yml` |
| A security problem | Private vulnerability report | `SECURITY.md` |

Blank issues are off (`.github/ISSUE_TEMPLATE/config.yml`), so the **New issue** page offers the two forms and links to Q&A, Show and tell and the private security report. `SUPPORT.md` says the same in a few lines, and GitHub links it from the new-issue page.

Every form asks people to leave out tokens, keys, database ids, private links and real names, since issues and discussions are public.

## Send feedback in the dashboard

**Status** in the sidebar (or **More** on a phone) has three links under **Send feedback**: **Report a problem**, **Suggest an idea** and **Ask a question**. Each opens the matching form on GitHub with Noggin version and the plugins that are on already filled in. Nothing is sent until the person reads the form and submits it; the dashboard sends nothing itself.

The links go to `FEEDBACK_URL`, the repository's address, `https://github.com/pattitums/noggin-brain` by default. Leave it empty to hide the links.

## Turn it on in GitHub

Do this in the public repository that releases are published to (the one `FEEDBACK_URL` names), since that's where people open issues. These are repository settings, not files, so they're done once by hand (you need admin access):

1. **Discussions:** Settings > General > Features > tick **Discussions**. GitHub creates the default categories, including **Q&A**, **Ideas** and **Show and tell**, whose slugs (`q-a`, `ideas`, `show-and-tell`) match the templates in `.github/DISCUSSION_TEMPLATE/`. Keep those names, or rename the template files to match.
2. **Private vulnerability reporting:** Settings > Security (Advisories) > **Private vulnerability reporting** > Enable. This makes **Report a vulnerability** appear on the Security tab.
3. **Labels:** the forms add `bug` or `enhancement` (GitHub's defaults) and `triage`. Create `triage` under Issues > Labels so new reports are easy to find, and remove it once you've looked.
4. Optional: Settings > General > **Automatically delete head branches**, and under Moderation options, **Interaction limits** if a thread gets out of hand.

## For a fork

A fork that's published on its own should send feedback to itself:

- set `FEEDBACK_URL` to the fork's address (or leave it empty to hide the links);
- change the repository address in `.github/ISSUE_TEMPLATE/config.yml`, `SECURITY.md` and `SUPPORT.md`;
- do the steps in "Turn it on in GitHub" for the fork.

## Looking after it

- Go through `triage` once a week: label, answer, or close with a reason.
- Move a question that turns out to be a bug to an issue (the issue page's **Convert to discussion** works the other way round).
- When a release fixes an issue, mention its number in `CHANGELOG.md` so people can follow it.
