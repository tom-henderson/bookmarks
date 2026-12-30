# Testing

## Running Tests Locally

```bash
# Install dependencies first
pip install -r requirements.txt
npm ci

# Run all tests
cd bookmarks
DJANGO_SETTINGS_MODULE=config.settings.test python manage.py test bookmarks api --verbosity=2

# Run a specific test module
DJANGO_SETTINGS_MODULE=config.settings.test python manage.py test bookmarks.tests.test_models

# Verify static file collection (catches JS package breakage)
DJANGO_SETTINGS_MODULE=config.settings.test python manage.py collectstatic --noinput
```

The test suite uses an in-memory SQLite database and MD5 password hashing for speed. No external services are required.

## What is Tested

### `bookmarks/tests/test_models.py`

**`BookmarkModelTests`** — validates the `Bookmark` model's fields and constraints:
- Required fields (only `url` is required)
- Optional `title` and `description` fields (nullable)
- Default values: `private=False`, `date_added` set to now
- Field length limits (url: 500 chars, title: 200 chars)
- Tag addition and retrieval via `django-taggit`
- Case-insensitive tag deduplication (`TAGGIT_CASE_INSENSITIVE=True`)
- String representation

**`BookmarkSignalTests`** — validates the post-save Slack webhook signal:
- No HTTP call when `SLACK_WEBHOOK_URL` is not configured
- HTTP call made with correct payload when webhook is configured
- Signal fires only on create, not on update
- Network exceptions are silenced and don't crash the save
- No HTTP call for a new bookmark with `notify = False`, or from `get_or_create_for_url(notify=False)`

**`BookmarkUrlKeyTests`**, **`BookmarkForUrlTests`**, **`GetOrCreateForUrlTests`**, **`BookmarkCleanTests`**: duplicate handling:
- `url_key` is set on save, including `save(update_fields=['url'])`, and follows URL changes
- `save()` refuses a second bookmark of a page, and a URL change onto a bookmarked page, with `IntegrityError`
- `for_url()` finds the same page in another URL form, oldest first
- `get_or_create_for_url()` creates a new page, returns an existing one unchanged, and returns the winner when the unique `url_key` refuses a racing insert
- `clean()` refuses a new bookmark, or an edit, that points at a page already bookmarked

### `bookmarks/tests/test_views.py`

**`BookmarksListViewTests`** — the main list view (`/`):
- Anonymous users see only public bookmarks; authenticated users see private ones too
- Search works across title, description, and tags
- Date range filtering (`date_added_from`, `date_added_to`)
- Pagination (20 bookmarks per page)
- Activity chart data is present in context
- Newest bookmarks appear first
- `search` context variable only set when a search term is present

**`BookmarkTagListViewTests`** — tag-filtered list (`/tag/<slug>/`):
- Filters to only bookmarks with the specified tag
- Context title includes the tag name
- Returns 404 for a tag slug that doesn't exist
- Respects public/private visibility

**`BookmarkCreateViewTests`** — create bookmark form (`/new/`):
- Redirects anonymous users to login
- Authenticated users get the form
- GET parameters (`url`, `title`, `description`) pre-fill form initial values
- Valid POST creates a bookmark and redirects
- Invalid/missing URL shows form errors

**`BookmarkCreateDuplicateTests`**: duplicates in the forms:
- `/new/?url=` for a bookmarked page redirects to its edit page, keeps `next`, and shows a message
- Posting a bookmarked page to the add or edit form is refused with a visible error

**`BookmarkUpdateViewTests`** — edit bookmark form (`/edit/<pk>/`):
- Redirects anonymous users to login
- Authenticated users get the form
- Valid POST updates the bookmark
- Returns 404 for a non-existent bookmark pk

**`ChartsViewTests`** — activity history page (`/charts/`):
- Renders correctly with no bookmarks (empty `activity_years`)
- Builds one chart entry per calendar year spanned by bookmarks
- Authenticated users include private bookmarks in charts; anonymous don't

**`AuthViewTests`** — login/logout:
- Login page renders
- Valid credentials redirect; invalid credentials re-render the form
- Logout redirects

**`RobotsTxtTests`** — `/robots.txt`:
- Served as `text/plain`
- Disallows the admin, login/logout and bookmark form pages

**`NavbarSearchAndFilterTests`** — navbar search and filter modal across pages:
- `/charts/` and other non-list pages (`/login/`, `/new/`, `/edit/<pk>/`, `/version/`) render the search form and `#filter-form` modal targeting `/` and load `bootstrap-datepicker`
- `/` renders a single `#filter-form` modal targeting `/` and preserves `date_added_from` / `date_added_to` values
- `/tag/<slug>/` keeps both forms scoped to the active tag page

### `bookmarks/tests/test_static.py`

Static files and npm package integration:
- Every `NPM_FILE_PATTERNS` entry matches a file in `node_modules`
- Every `{% static '...' %}` path in the templates can be found
- Catches files moved or dropped by JavaScript package upgrades
- Skipped when `node_modules/` is absent, unless `REQUIRE_NODE_MODULES` is set (as it is in the Docker `test` stage CI uses)

### `bookmarks/tests/test_utils.py`

**`BuildActivityChartTests`** — the `build_activity_chart()` utility function:
- Returns a dict with `weeks` and `month_labels`
- All counts are 0 for an empty queryset
- Level thresholds: 0→level 0, 1-2→level 1, 3-4→level 2, 5-7→level 3, 8+→level 4
- Bookmarks appear on the correct calendar date
- Day titles use correct singular/plural ("1 bookmark" vs "2 bookmarks")
- `clickable` is True only for days with bookmarks
- Month labels are valid abbreviations
- At least 12 month labels are generated for a full year
- Queryset filters are respected (e.g. excluding private bookmarks)

**`NormalizeUrlTests`**: the `normalize_url()` key:
- Ignores scheme, host case, trailing `.` on the host, default port, credentials, trailing `/`, percent-escape case, plain fragments, tracking parameters and query order
- Keeps `www.` (a different host), path case, other ports, route fragments (`#!`, `#/`), other, repeated and blank query parameters
- Leaves other schemes unchanged and never raises on unparseable URLs

### `bookmarks/tests/test_management.py`

**`ImportBookmarksCommandTests`** — the `importbookmarks` management command:
- Creates the correct number of bookmarks from a JSON file
- All fields are set correctly (url, title, description, private)
- Tags are added
- An empty JSON array creates no bookmarks
- A non-existent file path raises an exception
- Pages that are already bookmarked, or repeated in the file, are skipped

**`FindDuplicatesCommandTests`**: `findduplicates` applies the current `normalize_url()`, lists the bookmarks it would merge, and changes nothing.

**`BackfillUrlKeyMigrationTests`**: migration `0006` fills in `url_key` for existing bookmarks.

**`UniqueUrlKeyMigrationTests`**: migration `0007` refreshes stale `url_key` values, and stops without changing anything when a page is bookmarked more than once.

### `bookmarks/tests/test_admin.py`

**`BookmarkAdminPrivateFilterTests`**: the admin bookmark list offers a private filter, and filtering by it lists only private or only public bookmarks.

### `bookmarks/tests/test_remote_user.py`

**`RemoteUserSettingsTests`** — settings wiring for trusted proxy header auth (reloads `config.settings.base` with patched env vars):
- Disabled by default: no middleware, only `ModelBackend`
- `REMOTE_USER_HEADER` adds the middleware right after `AuthenticationMiddleware` and the backend before `ModelBackend`
- Field / create / admin-group env vars are parsed; an invalid `REMOTE_USER_FIELD` raises `ImproperlyConfigured`

**`RemoteUserDisabledTests`** — the `Remote-User` header is ignored when the feature is off

**`RemoteUserAuthTests`** — behaviour with the middleware/backend enabled via `override_settings`:
- Login by username; session persists on requests without the header; a different header user replaces the session
- Login by email (case-insensitive), without re-logging-in on every request; ambiguous emails are refused
- Unknown users rejected unless `REMOTE_USER_CREATE_UNKNOWN`; created users get the `Remote-Email` email and an unusable password
- Inactive users refused
- Admin groups grant and revoke `is_staff`/`is_superuser`; flags untouched unless both groups settings are set
- Password login still works, and a password session is kept when the header names the same user

### `api/tests/test_api.py`

**`APIBookmarksTests`** — `GET /api/all/`:
- Returns 200 with JSON content type
- Includes public bookmarks, excludes private ones
- Response includes all expected fields (title, description, date_added, tags, private, url)
- Tags are serialised as a list of strings

**`APIRecentBookmarksTests`** — `GET /api/recent/`:
- Returns 200
- Returns at most 10 results
- Excludes private bookmarks
- `Access-Control-Allow-Origin: *` header is present
- Results are ordered newest-first
- The `/api/all/` endpoint does NOT set the CORS header (validates intentional scope)

**`APITagsTests`** — `GET /api/tags/`:
- Returns 200
- Each tag has `name`, `slug`, and `num_items` fields
- `num_items` counts correctly across multiple bookmarks
- Tags are sorted alphabetically

**`APIAddBookmarkTests`**: `POST /api/add/`:
- Creates a bookmark with every field, including a past `date_added` and tags; only `url` is required
- Returns `200` with the existing bookmark unchanged (title, date, tags) for the same page in another URL form, including one bookmarked in the web UI
- Shortens titles over 200 characters; refuses a missing or invalid URL with `400`
- Posts to Slack by default, not with `notify: false`, and not for a page already bookmarked
- Refuses no token, a wrong token, and a session login with `401`; refuses `GET` with `405`
- A private bookmark stays out of `/api/all/`

## CI Workflows

### `test.yml` — Runs on every pull request

Triggered by: any pull request, or called by `build.yml`.

Steps:
1. Checkout code
2. Build the Dockerfile's `test` stage (`docker build --target test`): the production base image with the Python dependencies, npm packages installed with `npm ci` from `package-lock.json`, and `collectstatic` run
3. Run the Django test suite in it, with `REQUIRE_NODE_MODULES=1` so the static file tests can't be skipped

To run the same thing locally:

```bash
docker build --target test -t bookmarks-test .
docker run --rm -e DJANGO_SETTINGS_MODULE=config.settings.test bookmarks-test python /app/manage.py test bookmarks api
```

### `build.yml` — Runs on push to master

The `test` job now runs first (calling `test.yml`), and the Docker build (`container-build.yml`) only proceeds if tests pass. This prevents broken images from being pushed to the container registry.

## How to Add New Tests

1. Add test methods to the appropriate existing file, or create a new file in `bookmarks/bookmarks/tests/` or `bookmarks/api/tests/`
2. Use `django.test.TestCase` for tests that need the database; `SimpleTestCase` for tests that don't
3. Use `self.client.force_login(user)` rather than `self.client.login(...)` in view tests — it's faster and doesn't depend on password hashing
4. Use `@override_settings(...)` to test settings-dependent behaviour (e.g. Slack webhook)
5. Use `@patch(...)` from `unittest.mock` to avoid real HTTP calls in signal tests

## Detected Issues Fixed Alongside Tests

The following bugs were found while writing the tests and fixed in the same change:

- **`Bookmark.__unicode__`**: called `self.title[:40]` which raised `TypeError` when `title` is `None`. Fixed to `(self.title or '')[:40]`, and renamed to `__str__` (Python 3).
- **`importbookmarks.handle()`**: was missing the required `*args` positional parameter. Fixed to `handle(self, *args, **options)`.
- **`BookmarkTagList.get_context_data()`**: used `Tag.objects.get(slug=...)` which raised an unhandled `Tag.DoesNotExist` (500 in production) for unknown tag slugs. Fixed to `get_object_or_404(Tag, slug=...)`.
