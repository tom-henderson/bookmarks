import os

import requests
from django.core.management.base import BaseCommand, CommandError

from bookmarks.models import Bookmark
from bookmarks.utils import normalize_url


STARRED_STREAM = 'user/-/state/com.google/starred'
APPROX_DATE_TAG = 'star-date-approx'


class FreshRSSClient:
    """Read-only client for the FreshRSS Google Reader API."""

    def __init__(self, base_url, username, api_password, timeout=30):
        self.api_url = base_url.rstrip('/') + '/api/greader.php'
        self.timeout = timeout
        self.auth = self._login(username, api_password)

    def _login(self, username, api_password):
        response = requests.post(
            self.api_url + '/accounts/ClientLogin',
            data={'Email': username, 'Passwd': api_password},
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise CommandError('FreshRSS login failed: HTTP {}'.format(response.status_code))
        for line in response.text.splitlines():
            if line.startswith('Auth='):
                return line[len('Auth='):]
        raise CommandError('FreshRSS login response has no Auth token')

    def starred_items(self):
        continuation = None
        while True:
            params = {'n': 1000, 'output': 'json'}
            if continuation:
                params['c'] = continuation
            response = requests.get(
                self.api_url + '/reader/api/0/stream/contents/' + STARRED_STREAM,
                params=params,
                headers={'Authorization': 'GoogleLogin auth=' + self.auth},
                timeout=self.timeout,
            )
            response.raise_for_status()
            page = response.json()
            yield from page.get('items', [])
            continuation = page.get('continuation')
            if not continuation:
                return


def item_url(item):
    for key in ('canonical', 'alternate'):
        for link in item.get(key) or []:
            if link.get('href'):
                return link['href']
    return None


class Command(BaseCommand):
    help = (
        'List articles starred in FreshRSS that have no bookmark. '
        'With --apply, create the missing bookmarks.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Create the missing bookmarks. Without this, only report them.',
        )
        parser.add_argument('--tag', default='starred', help='Tag for created bookmarks.')
        parser.add_argument('--private', action='store_true', help='Create bookmarks as private.')

    def handle(self, *args, **options):
        client = FreshRSSClient(
            self._env('FRESHRSS_URL'),
            self._env('FRESHRSS_USER'),
            self._env('FRESHRSS_API_PASSWORD'),
        )

        bookmarked = set(Bookmark.objects.values_list('url_key', flat=True))
        starred = 0
        missing = []
        for item in client.starred_items():
            starred += 1
            url = item_url(item)
            if url is None:
                self.stderr.write('No link for starred item {}'.format(item.get('id')))
                continue
            key = normalize_url(url)
            if key in bookmarked:
                continue
            bookmarked.add(key)
            missing.append((url, item))

        for url, item in missing:
            self.stdout.write('{}  {}'.format(url, item.get('title') or ''))
            if options['apply']:
                self._create(url, item, options)

        self.stdout.write('{} starred, {} without a bookmark{}'.format(
            starred,
            len(missing),
            ', created' if options['apply'] and missing else '',
        ))

    def _create(self, url, item, options):
        feed_title = (item.get('origin') or {}).get('title')
        bookmark = Bookmark(
            url=url,
            title=(item.get('title') or '')[:200] or None,
            description='via {}'.format(feed_title) if feed_title else None,
            private=options['private'],
        )
        # FreshRSS does not expose when an item was starred, so date_added
        # is the time of this run and the bookmark is tagged as approximate.
        bookmark.skip_notify = True
        bookmark.save()
        bookmark.tags.add(options['tag'], APPROX_DATE_TAG)

    def _env(self, name):
        value = os.environ.get(name)
        if not value:
            raise CommandError('Set the {} environment variable'.format(name))
        return value
