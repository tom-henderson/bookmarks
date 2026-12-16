import json
import tempfile
import os
from unittest.mock import patch
from importlib import import_module
from io import StringIO

from django.apps import apps

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from bookmarks.models import Bookmark
from bookmarks.utils import normalize_url


SAMPLE_DATA = [
    {
        'title': 'First Bookmark',
        'description': 'First description',
        'date_added': '2024-01-15T10:00:00',
        'private': False,
        'url': 'https://first.example.com',
        'tags': ['python', 'web'],
    },
    {
        'title': 'Second Bookmark',
        'description': 'Second description',
        'date_added': '2024-02-20T12:00:00',
        'private': True,
        'url': 'https://second.example.com',
        'tags': ['django'],
    },
]


class ImportBookmarksCommandTests(TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False)
        self._tmp.close()

    def tearDown(self):
        os.unlink(self._tmp.name)

    def _write(self, data):
        with open(self._tmp.name, 'w') as f:
            json.dump(data, f)
        return self._tmp.name

    def test_import_creates_bookmarks(self):
        call_command('importbookmarks', self._write(SAMPLE_DATA))
        self.assertEqual(Bookmark.objects.count(), 2)

    def test_import_sets_url(self):
        call_command('importbookmarks', self._write(SAMPLE_DATA[:1]))
        self.assertEqual(Bookmark.objects.get().url, 'https://first.example.com')

    def test_import_sets_title(self):
        call_command('importbookmarks', self._write(SAMPLE_DATA[:1]))
        self.assertEqual(Bookmark.objects.get().title, 'First Bookmark')

    def test_import_sets_description(self):
        call_command('importbookmarks', self._write(SAMPLE_DATA[:1]))
        self.assertEqual(Bookmark.objects.get().description, 'First description')

    def test_import_sets_private(self):
        call_command('importbookmarks', self._write(SAMPLE_DATA))
        self.assertFalse(Bookmark.objects.get(url='https://first.example.com').private)
        self.assertTrue(Bookmark.objects.get(url='https://second.example.com').private)

    def test_import_sets_tags(self):
        call_command('importbookmarks', self._write(SAMPLE_DATA[:1]))
        tags = Bookmark.objects.get().tags.names()
        self.assertIn('python', tags)
        self.assertIn('web', tags)

    def test_import_empty_array_creates_nothing(self):
        call_command('importbookmarks', self._write([]))
        self.assertEqual(Bookmark.objects.count(), 0)

    def test_import_nonexistent_file_raises(self):
        with self.assertRaises((FileNotFoundError, CommandError)):
            call_command('importbookmarks', '/nonexistent/path/file.json')


class ImportBookmarksDuplicateTests(ImportBookmarksCommandTests):
    def test_import_skips_page_already_bookmarked(self):
        existing = Bookmark.objects.create(url='http://first.example.com/', title='Mine')
        call_command('importbookmarks', self._write(SAMPLE_DATA), stdout=StringIO())
        self.assertEqual(Bookmark.objects.count(), 2)
        existing.refresh_from_db()
        self.assertEqual(existing.title, 'Mine')
        self.assertEqual(list(existing.tags.names()), [])

    def test_import_skips_repeats_within_the_file(self):
        data = [SAMPLE_DATA[0], dict(SAMPLE_DATA[0], url='https://first.example.com/#top')]
        call_command('importbookmarks', self._write(data), stdout=StringIO())
        self.assertEqual(Bookmark.objects.count(), 1)


class FindDuplicatesCommandTests(TestCase):
    def _run(self):
        out = StringIO()
        call_command('findduplicates', stdout=out)
        return out.getvalue()

    def test_reports_nothing_when_clean(self):
        Bookmark.objects.create(url='https://example.com/a')
        Bookmark.objects.create(url='https://example.com/b')
        self.assertIn('No page is bookmarked more than once.', self._run())

    def _run_with_looser_rules(self):
        # Simulate a change to normalize_url() that would merge two
        # bookmarks the stored url_key keeps apart.
        def looser(url):
            return normalize_url(url).removeprefix('www.')
        with patch('bookmarks.management.commands.findduplicates.normalize_url', looser):
            return self._run()

    def test_lists_pages_the_current_rules_would_merge(self):
        a1 = Bookmark.objects.create(url='https://example.com/a')
        a2 = Bookmark.objects.create(url='https://www.example.com/a')
        Bookmark.objects.create(url='https://example.com/b')
        out = self._run_with_looser_rules()
        self.assertIn('example.com/a\n', out)
        self.assertIn('  {}  '.format(a1.pk), out)
        self.assertIn('  {}  '.format(a2.pk), out)
        self.assertNotIn('example.com/b', out)
        self.assertIn('1 pages are bookmarked more than once.', out)

    def test_changes_nothing(self):
        Bookmark.objects.create(url='https://example.com/a')
        Bookmark.objects.create(url='https://www.example.com/a')
        self._run_with_looser_rules()
        self.assertEqual(
            sorted(Bookmark.objects.values_list('url_key', flat=True)),
            ['example.com/a', 'www.example.com/a'])


class BackfillUrlKeyMigrationTests(TestCase):
    def test_backfill_sets_url_key(self):
        migration = import_module('bookmarks.migrations.0006_bookmark_url_key')
        a = Bookmark.objects.create(url='https://www.example.com/a/')
        b = Bookmark.objects.create(url='https://example.com/b?utm_source=x')
        for bookmark in (a, b):
            Bookmark.objects.filter(pk=bookmark.pk).update(url_key='stale-{}'.format(bookmark.pk))
        migration.backfill_url_key(apps, None)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(a.url_key, 'www.example.com/a')
        self.assertEqual(b.url_key, 'example.com/b')


class UniqueUrlKeyMigrationTests(TestCase):
    def setUp(self):
        self.migration = import_module('bookmarks.migrations.0007_unique_bookmark_url_key')

    def test_refreshes_stale_keys(self):
        b = Bookmark.objects.create(url='https://example.com/a/')
        Bookmark.objects.filter(pk=b.pk).update(url_key='stale')
        self.migration.refresh_and_check_url_keys(apps, None)
        b.refresh_from_db()
        self.assertEqual(b.url_key, 'example.com/a')

    def test_refuses_to_continue_when_a_page_is_bookmarked_twice(self):
        a = Bookmark.objects.create(url='https://example.com/a')
        Bookmark.objects.create(url='https://www.example.com/a')
        Bookmark.objects.filter(pk=a.pk).update(url_key='stale')

        # Rules under which the two bookmarks are the same page.
        def looser(url):
            return normalize_url(url).removeprefix('www.')

        with patch.object(self.migration, 'normalize_url', looser):
            with self.assertRaisesMessage(RuntimeError, 'findduplicates'):
                self.migration.refresh_and_check_url_keys(apps, None)
        # Nothing was changed.
        a.refresh_from_db()
        self.assertEqual(a.url_key, 'stale')
