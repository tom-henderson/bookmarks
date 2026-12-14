# Bookmarks Sync for FreshRSS

A FreshRSS user extension that saves each starred article to the bookmarks app, with the time it was starred.

It uses the `EntriesFavorite` hook, which FreshRSS calls whenever an entry is starred: in the web UI, or through the Google Reader or Fever API. Stars made in NetNewsWire, Reeder and other API clients are therefore included.

Requires FreshRSS 1.30.0 or later, and a bookmarks app with `POST /api/bookmarks/`.

## How it works

1. When an article is starred, the extension adds its link, title, feed name and the current time to a queue file (`data/users/<user>/extensions/BookmarksSync/outbox.jsonl`). Then it sends the queue.
2. Each item is posted to `<bookmarks URL>/api/bookmarks/` with `date_added` set to the time it was starred. The bookmarks app creates the bookmark, or leaves an existing bookmark for the same page unchanged.
3. An item leaves the queue when the bookmarks app returns `200` or `201`, or rejects it as invalid (`400`, logged). Any other result keeps the item and stops the send, so an unreachable server costs one 3-second timeout.
4. The queue is sent again at the end of every feed refresh and when the configuration is saved. Items queued during an outage keep their original star time.

Unstarring an article does not change the bookmark. Starring it again does not create a second bookmark.

### Star time

The star time is the time FreshRSS receives the star. A client that syncs later, such as a phone that was offline, sends the star when it syncs. The bookmark gets that time.

## Install

1. Copy `xExtension-BookmarksSync` into the FreshRSS `extensions` directory. For the Docker image, that is `/var/www/FreshRSS/extensions/`.

   The bookmarks image also contains the extension, at `/freshrss/xExtension-BookmarksSync`. With Docker Engine 28.1+ and Compose 2.35+, FreshRSS can mount it from there, which keeps the extension at the same version as the API:

   ```yaml
   services:
     freshrss:
       volumes:
         - type: image
           source: ghcr.io/tom-henderson/bookmarks/bookmarks:<version>
           target: /var/www/FreshRSS/extensions/xExtension-BookmarksSync
           image:
             subpath: freshrss/xExtension-BookmarksSync
   ```

   The mount is read-only, which the extension doesn't mind: its queue is in the FreshRSS `data` directory. A new version takes effect when the FreshRSS container is recreated.
2. In the bookmarks app, create a token: `python manage.py drf_create_token <username>`.
3. In FreshRSS, go to Settings > Extensions, enable **Bookmarks Sync**, and open its settings:
   - **Bookmarks URL**: the base URL of the bookmarks app, e.g. `https://bookmarks.example.com`. Use `https`: a redirect from `http` is not followed.
   - **API token**: the token from step 2. The field is always shown empty. Leave it empty to keep the saved token.
   - **Tags**: comma-separated tags for new bookmarks. The default is `starred`.
   - **Private**: create the bookmarks as private.

The settings page also shows how many starred articles are waiting to be sent.

If the bookmarks app is behind a proxy with forward authentication, route `/api/bookmarks/` around it. The token is the only credential on that path.

## Troubleshooting

The extension logs to the FreshRSS user log (Settings > Logs) with the prefix `BookmarksSync:`. A failed send is logged as a warning and retried. Starring never fails because of the extension.

To find starred articles that have no bookmark, run `python manage.py reconcilefreshrss` in the bookmarks app.
