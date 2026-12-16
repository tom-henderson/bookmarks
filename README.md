# Bookmarks

Bookmark manager to replace del.icio.us.

[![Updates](https://pyup.io/repos/github/tom-henderson/bookmarks/shield.svg)](https://pyup.io/repos/github/tom-henderson/bookmarks/)
[![Python 3](https://pyup.io/repos/github/tom-henderson/bookmarks/python-3-shield.svg)](https://pyup.io/repos/github/tom-henderson/bookmarks/)
[![Known Vulnerabilities](https://snyk.io/test/github/tom-henderson/bookmarks/badge.svg)](https://snyk.io/test/github/tom-henderson/bookmarks)


## Libraries Used:

### Django
- [Django](https://www.djangoproject.com/)
- [Django REST Framework](http://www.django-rest-framework.org/)
- [dj-database-url](https://github.com/kennethreitz/dj-database-url)
- [whitenoise](https://github.com/evansd/whitenoise)
- [django-taggit](https://github.com/alex/django-taggit)
- [django-taggit-helpers](https://github.com/mfcovington/django-taggit-helpers)
- [django-npm](https://github.com/kevin1024/django-npm)

### JavaScript
- [typeahead](https://github.com/twitter/typeahead.js)
- [bootstrap-datepicker](https://github.com/eternicode/bootstrap-datepicker)
- [bootstrap-tokenfield](https://github.com/sliptree/bootstrap-tokenfield)

### Integrations
- Heroku Slack Webhooks

## Trusted proxy header (remote user) authentication

Optional, and **disabled by default**. When the app runs behind a reverse proxy
that authenticates users itself (e.g. Traefik `forwardAuth` with Tinyauth /
Pocket ID), the proxy can pass the logged-in user's identity in a request
header and Django will log that user in automatically. The normal
username/password login keeps working as a fallback.

| Variable | Default | Description |
| --- | --- | --- |
| `REMOTE_USER_HEADER` | _(unset)_ | Header carrying the user identity as sent on the wire, e.g. `Remote-User`. Unset or empty disables the feature completely (the middleware and backend are not installed). |
| `REMOTE_USER_FIELD` | `username` | User field matched against the header value: `username` or `email` (email matching is case-insensitive; if several users share the email, login is refused and a warning is logged). |
| `REMOTE_USER_CREATE_UNKNOWN` | `false` | `true` to create a user when no match is found. With `username`, the email is taken from the `Remote-Email` header if present; with `email`, the email is used as both email and username. New users have an unusable password and no staff rights. |
| `REMOTE_USER_GROUPS_HEADER` | _(unset)_ | Header carrying comma-separated group names, e.g. `Remote-Groups`. |
| `REMOTE_USER_ADMIN_GROUPS` | _(unset)_ | Comma-separated group names, e.g. `admins`. When this **and** `REMOTE_USER_GROUPS_HEADER` are set, every proxy login sets `is_staff` and `is_superuser` to whether the user is in one of these groups (granted and revoked). If either is unset, those flags are never changed. |

Example (Docker environment):

```yaml
environment:
  REMOTE_USER_HEADER: Remote-User
  REMOTE_USER_FIELD: username
  REMOTE_USER_CREATE_UNKNOWN: "false"
  REMOTE_USER_GROUPS_HEADER: Remote-Groups
  REMOTE_USER_ADMIN_GROUPS: admins
```

The session is persistent: the header only needs to be present on the routes
that go through the proxy's auth (e.g. `/login/` and `/admin/`), and the user
stays logged in elsewhere. If the header later names a different user, a
session created from the header is replaced with that user.

> **Security warning:** the header is trusted blindly. Only enable this when
> the app is reachable **exclusively** through a proxy that sets these headers
> on authenticated routes and strips any client-supplied `Remote-*` headers on
> **every** route (including public ones). If the container port is reachable
> directly, or any route forwards client headers unchanged, anyone can log in
> as any user, including an admin.

## Testing

```bash
pip install -r requirements.txt && npm install
cd bookmarks && DJANGO_SETTINGS_MODULE=config.settings.test python manage.py test bookmarks api
```

See [TESTING.md](TESTING.md) for full details on what is tested and how CI works.

## Bookmarklet
```
javascript:(function($){url='http://127.0.0.1:8000/new/';url+='?url='+encodeURIComponent(window.location.href);url+='&title='+encodeURIComponent(document.title);url+='&description='+encodeURIComponent(''+(window.getSelection?window.getSelection():document.getSelection?document.getSelection():document.selection.createRange().text));window.open(url,"_self");})();
```

If the page is already bookmarked, the bookmarklet opens the existing bookmark for editing instead.

## Saving bookmarks through the API

`POST /api/bookmarks/` bookmarks a page for another service, such as a feed reader. If the page is already bookmarked (see [Duplicate bookmarks](#duplicate-bookmarks)), it returns `200` with the existing bookmark, unchanged. Otherwise it returns `201` with the new bookmark. The first save wins, including its `date_added`, so sending the same page again is safe.

```bash
curl -X POST https://bookmarks.example.com/api/bookmarks/ \
  -H "Authorization: Token <token>" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/article", "title": "An article", "tags": ["starred"], "date_added": "2026-12-16T09:30:00+13:00"}'
```

| Field | Required | Description |
| --- | --- | --- |
| `url` | yes | The page. |
| `title` | no | Shortened to 200 characters if longer. |
| `description` | no | |
| `tags` | no | A list of tag names. |
| `private` | no | Default `false`. |
| `date_added` | no | ISO 8601. Default: now. |
| `notify` | no | Default `true`. `false` saves without a Slack post, for bulk imports. |

Only token authentication is accepted, not a logged-in session. Create a token for a user with

```
python bookmarks/manage.py drf_create_token <username>
```

or in the admin under **Auth Token**. The token is the only credential on this route, so serve it over HTTPS only. If your proxy puts its own login (e.g. Traefik `forwardAuth`) in front of `/api/`, exclude `/api/bookmarks/` from it, or other services can't reach it.

## Duplicate bookmarks

Two URLs are the same page when `normalize_url()` (`bookmarks/bookmarks/utils.py`) gives them the same key. It ignores, for example, `http` vs `https`, a trailing `/`, the fragment, `utm_*` and other tracking parameters, and the order of query parameters. Each bookmark stores its key in `url_key`, which is unique, so a page can only be bookmarked once.

- The add and edit forms and the admin refuse a URL whose page is already bookmarked (`Bookmark.clean()`).
- Code that creates bookmarks should use `Bookmark.objects.get_or_create_for_url(url, **fields)`, which returns the existing bookmark unchanged if there is one. `importbookmarks` does this, so it skips pages that are already bookmarked.
- `Bookmark.save()` of a page that is already bookmarked fails with an `IntegrityError`.

### Changing the rules

To change what counts as the same page, change `normalize_url()`, then first run

```
python bookmarks/manage.py findduplicates
```

It applies the current `normalize_url()` to every bookmark, so it lists the bookmarks that the new rules would merge. Delete the extras, then add a migration that refreshes `url_key`, like `0007_unique_bookmark_url_key`. That migration refuses to run, and changes nothing, while any page is bookmarked more than once.

### Django 2.0

Create python3 virtual environment

```
npm ci
python3 -m venv .env
source .env/bin/activate
pip install -r requirements/local.txt
python bookmarks/manage.py migrate
python bookmarks/manage.py collectstatic
python bookmarks/manage.py runserver
```

## Dependency updates

[Renovate](https://docs.renovatebot.com/) opens a PR for each new version of the
Python packages in `requirements.txt`, the npm packages in `package.json`, the
`python` and `node` base images in the `Dockerfile`, and the actions used in
`.github/workflows`. PRs are labelled `renovate` plus `python`, `javascript`,
`docker` or `github-actions`, and the test workflow runs on each one. Renovate
rebases open PRs whenever `master` moves (`rebaseWhen: behind-base-branch`),
so their test results always reflect the current `master`.

- `renovate.json`: Renovate config.
- `.github/workflows/renovate.yml`: runs Renovate daily at 14:20 UTC (3:20am NZDT / 2:20am NZST),
  or on demand from Actions > Renovate > Run workflow. It needs a classic PAT with
  `repo` scope in the `RENOVATE_TOKEN` secret; PRs opened with the built-in
  `GITHUB_TOKEN` wouldn't trigger the test workflow.

To review the open PRs, run `/analyse-renovate-prs` in Claude Code
(`.claude/skills/analyse-renovate-prs`). It researches each update against how
the app uses the package, posts an impact analysis comment, and labels the PR
`safe`, `caution`, `risky` or `dangerous`.

Closing a Renovate PR without merging tells Renovate to ignore that version (or
that major, for a major update). To hold a package back permanently, add an
`allowedVersions` package rule to `renovate.json`.
