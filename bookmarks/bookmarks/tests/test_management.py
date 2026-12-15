import json
import tempfile
import os
from importlib import import_module
from io import StringIO

from django.apps import apps

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from bookmarks.models import Bookmark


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
        existing = Bookmark.objects.create(url='http://www.first.example.com/', title='Mine')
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

    def test_lists_each_group(self):
        a1 = Bookmark.objects.create(url='https://example.com/a')
        a2 = Bookmark.objects.create(url='http://www.example.com/a/')
        Bookmark.objects.create(url='https://example.com/b')
        out = self._run()
        self.assertIn('example.com/a\n', out)
        self.assertIn('  {}  '.format(a1.pk), out)
        self.assertIn('http://www.example.com/a/', out)
        self.assertNotIn('example.com/b', out)
        self.assertIn('1 pages are bookmarked more than once.', out)

    def test_changes_nothing(self):
        Bookmark.objects.create(url='https://example.com/a')
        Bookmark.objects.create(url='https://example.com/a/')
        self._run()
        self.assertEqual(Bookmark.objects.count(), 2)


class BackfillUrlKeyMigrationTests(TestCase):
    def test_backfill_sets_url_key(self):
        migration = import_module('bookmarks.migrations.0006_bookmark_url_key')
        a = Bookmark.objects.create(url='https://www.example.com/a/')
        b = Bookmark.objects.create(url='https://example.com/b?utm_source=x')
        Bookmark.objects.update(url_key='')
        migration.backfill_url_key(apps, None)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(a.url_key, 'example.com/a')
        self.assertEqual(b.url_key, 'example.com/b')
