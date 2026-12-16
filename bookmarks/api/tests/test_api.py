from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from django.utils import timezone
from rest_framework.test import APITestCase

from bookmarks.models import Bookmark


def _make_bookmark(url='https://example.com', title='Test', private=False, **kwargs):
    return Bookmark.objects.create(url=url, title=title, private=private, **kwargs)


class APIBookmarksTests(APITestCase):
    def setUp(self):
        self.public = _make_bookmark('https://public.com', 'Public Bookmark')
        self.public.tags.add('python')
        self.private = _make_bookmark('https://private.com', 'Private Bookmark', private=True)

    def test_returns_200(self):
        response = self.client.get('/api/all/')
        self.assertEqual(response.status_code, 200)

    def test_returns_json(self):
        response = self.client.get('/api/all/')
        self.assertIn('application/json', response['Content-Type'])

    def test_lists_public_bookmarks(self):
        response = self.client.get('/api/all/')
        urls = [b['url'] for b in response.data]
        self.assertIn('https://public.com', urls)

    def test_excludes_private_bookmarks(self):
        response = self.client.get('/api/all/')
        urls = [b['url'] for b in response.data]
        self.assertNotIn('https://private.com', urls)

    def test_bookmark_fields_present(self):
        response = self.client.get('/api/all/')
        self.assertGreater(len(response.data), 0)
        bookmark = response.data[0]
        for field in ('title', 'description', 'date_added', 'tags', 'private', 'url'):
            self.assertIn(field, bookmark)

    def test_tags_serialised_as_list(self):
        response = self.client.get('/api/all/')
        bookmark = next(b for b in response.data if b['url'] == 'https://public.com')
        self.assertIsInstance(bookmark['tags'], list)
        self.assertIn('python', bookmark['tags'])


class APIRecentBookmarksTests(APITestCase):
    def setUp(self):
        past = timezone.now() - timezone.timedelta(days=365)
        for i in range(15):
            _make_bookmark(
                f'https://recent{i}.com',
                f'Recent {i}',
                date_added=past
            )
        _make_bookmark('https://private-recent.com', 'Private Recent', private=True)

    def test_returns_200(self):
        response = self.client.get('/api/recent/')
        self.assertEqual(response.status_code, 200)

    def test_returns_at_most_10(self):
        response = self.client.get('/api/recent/')
        self.assertEqual(len(response.data), 10)

    def test_excludes_private(self):
        response = self.client.get('/api/recent/')
        urls = [b['url'] for b in response.data]
        self.assertNotIn('https://private-recent.com', urls)

    def test_cors_header_present(self):
        response = self.client.get('/api/recent/')
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')

    def test_all_endpoint_lacks_cors_header(self):
        response = self.client.get('/api/all/')
        self.assertNotIn('Access-Control-Allow-Origin', response)

    def test_ordering_newest_first(self):
        _make_bookmark(
            'https://older-recent.com', 'Older',
            date_added=timezone.now() - timezone.timedelta(hours=1)
        )
        _make_bookmark(
            'https://newer-recent.com', 'Newer',
            date_added=timezone.now()
        )
        response = self.client.get('/api/recent/')
        urls = [b['url'] for b in response.data]
        self.assertIn('https://newer-recent.com', urls)
        self.assertIn('https://older-recent.com', urls)
        self.assertLess(urls.index('https://newer-recent.com'),
                        urls.index('https://older-recent.com'))


class APITagsTests(APITestCase):
    def setUp(self):
        b1 = _make_bookmark('https://one.com', 'One')
        b2 = _make_bookmark('https://two.com', 'Two')
        b1.tags.add('python')
        b1.tags.add('django')
        b2.tags.add('python')

    def test_returns_200(self):
        response = self.client.get('/api/tags/')
        self.assertEqual(response.status_code, 200)

    def test_tags_have_required_fields(self):
        response = self.client.get('/api/tags/')
        self.assertGreater(len(response.data), 0)
        for tag in response.data:
            self.assertIn('name', tag)
            self.assertIn('slug', tag)
            self.assertIn('num_items', tag)

    def test_num_items_count_correct(self):
        response = self.client.get('/api/tags/')
        tags_by_name = {t['name']: t for t in response.data}
        self.assertEqual(tags_by_name['python']['num_items'], 2)
        self.assertEqual(tags_by_name['django']['num_items'], 1)

    def test_ordering_alphabetically(self):
        response = self.client.get('/api/tags/')
        names = [t['name'] for t in response.data]
        self.assertEqual(names, sorted(names))


@override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
class APISaveBookmarkTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('feeds', 'feeds@example.com', 'password')
        self.token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)
        self.url = reverse('api_save_bookmark')
        slack = patch('bookmarks.models.requests.post')
        self.slack = slack.start()
        self.addCleanup(slack.stop)

    def _post(self, **data):
        return self.client.post(self.url, data, format='json')

    def test_creates_bookmark(self):
        starred = timezone.now() - timedelta(days=400)
        response = self._post(
            url='https://example.com/article',
            title='An article',
            description='via Example feed',
            tags=['starred', 'reading'],
            private=True,
            date_added=starred.isoformat(),
        )
        self.assertEqual(response.status_code, 201)
        bookmark = Bookmark.objects.get()
        self.assertEqual(bookmark.url, 'https://example.com/article')
        self.assertEqual(bookmark.title, 'An article')
        self.assertEqual(bookmark.description, 'via Example feed')
        self.assertTrue(bookmark.private)
        self.assertEqual(bookmark.date_added, starred)
        self.assertCountEqual(bookmark.tags.names(), ['starred', 'reading'])
        self.assertEqual(response.data['url'], 'https://example.com/article')
        self.assertCountEqual(response.data['tags'], ['starred', 'reading'])

    def test_only_url_is_required(self):
        before = timezone.now()
        response = self._post(url='https://example.com/article')
        self.assertEqual(response.status_code, 201)
        bookmark = Bookmark.objects.get()
        self.assertGreaterEqual(bookmark.date_added, before)
        self.assertFalse(bookmark.private)
        self.assertEqual(list(bookmark.tags.names()), [])

    def test_same_page_returns_existing_bookmark_unchanged(self):
        first_date = timezone.now() - timedelta(days=30)
        self._post(url='https://example.com/article', title='First',
                   tags=['starred'], date_added=first_date.isoformat())
        response = self._post(
            url='http://example.com/article/?utm_source=rss#comments',
            title='Second',
            tags=['other'],
            date_added=timezone.now().isoformat(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bookmark.objects.count(), 1)
        bookmark = Bookmark.objects.get()
        self.assertEqual(bookmark.title, 'First')
        self.assertEqual(bookmark.date_added, first_date)
        self.assertEqual(list(bookmark.tags.names()), ['starred'])
        self.assertEqual(response.data['title'], 'First')

    def test_page_bookmarked_in_the_web_ui_is_left_alone(self):
        Bookmark.objects.create(url='https://example.com/article', title='Mine')
        response = self._post(url='https://example.com/article', title='From feed')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bookmark.objects.get().title, 'Mine')

    def test_long_title_is_shortened(self):
        response = self._post(url='https://example.com/article', title='x' * 300)
        self.assertEqual(response.status_code, 201)
        title = Bookmark.objects.get().title
        self.assertEqual(len(title), 200)
        self.assertTrue(title.endswith('…'))

    def test_invalid_url_is_refused(self):
        response = self._post(url='not a url')
        self.assertEqual(response.status_code, 400)
        self.assertIn('url', response.data)
        self.assertFalse(Bookmark.objects.exists())

    def test_missing_url_is_refused(self):
        response = self._post(title='No URL')
        self.assertEqual(response.status_code, 400)
        self.assertIn('url', response.data)

    def test_posts_to_slack_by_default(self):
        self._post(url='https://example.com/article')
        self.slack.assert_called_once()

    def test_notify_false_skips_slack(self):
        response = self._post(url='https://example.com/article', notify=False)
        self.assertEqual(response.status_code, 201)
        self.slack.assert_not_called()

    def test_existing_page_does_not_post_to_slack(self):
        Bookmark.objects.create(url='https://example.com/article')
        self.slack.reset_mock()
        self._post(url='https://example.com/article')
        self.slack.assert_not_called()

    def test_no_token_is_refused(self):
        self.client.credentials()
        response = self._post(url='https://example.com/article')
        self.assertEqual(response.status_code, 401)
        self.assertFalse(Bookmark.objects.exists())

    def test_wrong_token_is_refused(self):
        self.client.credentials(HTTP_AUTHORIZATION='Token wrong')
        response = self._post(url='https://example.com/article')
        self.assertEqual(response.status_code, 401)

    def test_session_login_is_not_enough(self):
        # Only tokens are accepted, so a browser session can't be used to
        # post here from another site.
        self.client.credentials()
        self.client.force_login(self.user)
        response = self._post(url='https://example.com/article')
        self.assertEqual(response.status_code, 401)

    def test_get_is_not_allowed(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)

    def test_private_bookmark_stays_out_of_public_list(self):
        self._post(url='https://example.com/secret', private=True)
        response = self.client.get(reverse('api_all'))
        self.assertEqual(response.data, [])
