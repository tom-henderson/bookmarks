from unittest.mock import patch, MagicMock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from bookmarks.models import Bookmark


class BookmarkModelTests(TestCase):
    def test_create_with_required_fields(self):
        b = Bookmark.objects.create(url='https://example.com')
        self.assertIsNotNone(b.pk)

    def test_title_optional(self):
        b = Bookmark.objects.create(url='https://example.com', title=None)
        self.assertIsNone(b.title)

    def test_description_optional(self):
        b = Bookmark.objects.create(url='https://example.com', description=None)
        self.assertIsNone(b.description)

    def test_default_private_false(self):
        b = Bookmark.objects.create(url='https://example.com')
        self.assertFalse(b.private)

    def test_private_can_be_true(self):
        b = Bookmark.objects.create(url='https://example.com', private=True)
        self.assertTrue(b.private)

    def test_date_added_defaults_to_now(self):
        before = timezone.now()
        b = Bookmark.objects.create(url='https://example.com')
        after = timezone.now()
        self.assertGreaterEqual(b.date_added, before)
        self.assertLessEqual(b.date_added, after)

    def test_url_accepts_500_chars(self):
        long_url = 'https://example.com/' + 'a' * 480
        self.assertEqual(len(long_url), 500)
        b = Bookmark.objects.create(url=long_url)
        self.assertIsNotNone(b.pk)

    def test_title_accepts_200_chars(self):
        b = Bookmark.objects.create(url='https://example.com', title='x' * 200)
        self.assertEqual(len(b.title), 200)

    def test_tags_can_be_added(self):
        b = Bookmark.objects.create(url='https://example.com')
        b.tags.add('python', 'django')
        self.assertEqual(b.tags.count(), 2)
        self.assertIn('python', b.tags.names())
        self.assertIn('django', b.tags.names())

    def test_tags_case_insensitive(self):
        # TAGGIT_CASE_INSENSITIVE=True means "Python" and "python" are the same tag
        b = Bookmark.objects.create(url='https://example.com')
        b.tags.add('Python')
        b.tags.add('python')
        self.assertEqual(b.tags.count(), 1)

    def test_str_representation_with_title(self):
        b = Bookmark.objects.create(url='https://example.com', title='My Bookmark')
        result = str(b)
        self.assertIn('My Bookmark', result)

    def test_str_representation_with_none_title(self):
        b = Bookmark.objects.create(url='https://example.com', title=None)
        # Should not raise TypeError — fixed in models.py
        result = str(b)
        self.assertIsInstance(result, str)


class BookmarkSignalTests(TestCase):
    def test_no_notification_when_no_webhook_url(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            Bookmark.objects.create(url='https://example.com', title='Test')
            mock_post.assert_not_called()

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_slack_notification_sent_on_create(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            Bookmark.objects.create(url='https://example.com', title='Test')
            mock_post.assert_called_once()
            call_args = mock_post.call_args
            self.assertEqual(call_args[0][0], 'https://hooks.slack.com/test')
            payload = call_args[1]['json']
            self.assertIn('https://example.com', payload['text'])

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_no_notification_on_update(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            b = Bookmark.objects.create(url='https://example.com', title='Test')
            b.title = 'Updated'
            b.save()
            # Only called once (on create), not on update
            mock_post.assert_called_once()

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_no_notification_when_notify_is_false(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            b = Bookmark(url='https://example.com', title='Test')
            b.notify = False
            b.save()
            mock_post.assert_not_called()

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_get_or_create_for_url_notifies_by_default(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            Bookmark.objects.get_or_create_for_url('https://example.com')
            mock_post.assert_called_once()

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_get_or_create_for_url_without_notify(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            _, created = Bookmark.objects.get_or_create_for_url(
                'https://example.com', notify=False)
            self.assertTrue(created)
            mock_post.assert_not_called()

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_notification_failure_does_not_crash(self):
        with patch('bookmarks.models.requests.post', side_effect=Exception('network error')):
            # Should not raise — signal silences exceptions
            Bookmark.objects.create(url='https://example.com', title='Test')


class BookmarkUrlKeyTests(TestCase):
    def test_url_key_set_on_create(self):
        b = Bookmark.objects.create(url='https://www.example.com/a/?utm_source=x')
        self.assertEqual(b.url_key, 'www.example.com/a')

    def test_url_key_follows_url_change(self):
        b = Bookmark.objects.create(url='https://example.com/a')
        b.url = 'https://example.com/b'
        b.save()
        b.refresh_from_db()
        self.assertEqual(b.url_key, 'example.com/b')

    def test_url_key_saved_with_update_fields(self):
        b = Bookmark.objects.create(url='https://example.com/a')
        b.url = 'https://example.com/b'
        b.save(update_fields=['url'])
        b.refresh_from_db()
        self.assertEqual(b.url_key, 'example.com/b')

    def test_save_refuses_a_second_bookmark_of_a_page(self):
        Bookmark.objects.create(url='https://example.com/a')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Bookmark.objects.create(url='http://example.com/a/')
        self.assertEqual(Bookmark.objects.count(), 1)

    def test_save_refuses_changing_url_to_a_bookmarked_page(self):
        Bookmark.objects.create(url='https://example.com/a')
        b = Bookmark.objects.create(url='https://example.com/b')
        b.url = 'https://example.com/a#top'
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                b.save()


class BookmarkForUrlTests(TestCase):
    def test_finds_same_page_in_another_form(self):
        b = Bookmark.objects.create(url='https://example.com/a')
        self.assertEqual(list(Bookmark.objects.for_url('http://Example.com/a/#top')), [b])

    def test_ignores_other_pages(self):
        Bookmark.objects.create(url='https://example.com/a')
        self.assertFalse(Bookmark.objects.for_url('https://example.com/b').exists())



class GetOrCreateForUrlTests(TestCase):
    def test_creates_when_new(self):
        when = timezone.now() - timezone.timedelta(days=30)
        b, created = Bookmark.objects.get_or_create_for_url(
            'https://example.com/a', title='A', date_added=when)
        self.assertTrue(created)
        self.assertEqual(b.url, 'https://example.com/a')
        self.assertEqual(b.title, 'A')
        self.assertEqual(b.date_added, when)

    def test_returns_existing_unchanged(self):
        original = Bookmark.objects.create(url='https://example.com/a', title='Original')
        b, created = Bookmark.objects.get_or_create_for_url(
            'http://example.com/a/?utm_source=rss', title='New')
        self.assertFalse(created)
        self.assertEqual(b, original)
        b.refresh_from_db()
        self.assertEqual(b.title, 'Original')
        self.assertEqual(Bookmark.objects.count(), 1)


    def test_returns_winner_of_a_race(self):
        # Another request creates the bookmark between the lookup and the
        # insert, so the lookup misses it and the unique url_key refuses the
        # insert. No mock of create(): the database refuses it.
        winner = Bookmark.objects.create(url='https://example.com/a')
        missed = MagicMock()
        missed.first.return_value = None
        real_for_url = Bookmark.objects.for_url
        with patch.object(Bookmark.objects, 'for_url',
                          side_effect=[missed, real_for_url('https://example.com/a')]):
            b, created = Bookmark.objects.get_or_create_for_url('https://example.com/a')
        self.assertFalse(created)
        self.assertEqual(b, winner)
        self.assertEqual(Bookmark.objects.count(), 1)

    def test_integrity_error_for_another_reason_is_raised(self):
        with patch.object(Bookmark, 'save', side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                Bookmark.objects.get_or_create_for_url('https://example.com/a')


class BookmarkCleanTests(TestCase):
    def test_new_bookmark_of_new_page_is_valid(self):
        Bookmark.objects.create(url='https://example.com/a')
        Bookmark(url='https://example.com/b').full_clean()

    def test_new_bookmark_of_bookmarked_page_is_refused(self):
        Bookmark.objects.create(url='https://example.com/a')
        with self.assertRaises(ValidationError) as cm:
            Bookmark(url='http://example.com/a/').full_clean()
        self.assertEqual(cm.exception.error_dict['url'][0].code, 'duplicate')

    def test_editing_a_bookmark_is_valid(self):
        b = Bookmark.objects.create(url='https://example.com/a')
        b.title = 'Changed'
        b.url = 'https://example.com/a/'
        b.full_clean()

    def test_changing_url_to_a_bookmarked_page_is_refused(self):
        Bookmark.objects.create(url='https://example.com/a')
        b = Bookmark.objects.create(url='https://example.com/b')
        b.url = 'https://example.com/a'
        with self.assertRaises(ValidationError):
            b.full_clean()
