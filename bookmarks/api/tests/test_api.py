from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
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


class APISaveBookmarkTests(APITestCase):
    def setUp(self):
        user = User.objects.create_user('tom')
        self.token = Token.objects.create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION='Token ' + self.token.key)

    def _post(self, **data):
        return self.client.post('/api/bookmarks/', data, format='json')

    def test_creates_a_bookmark_and_returns_201(self):
        response = self._post(
            url='https://example.com/post',
            title='A post',
            description='via Example',
            tags=['starred'],
            private=True,
            date_added='2021-03-04T05:06:07Z',
        )
        self.assertEqual(response.status_code, 201)
        bookmark = Bookmark.objects.get()
        self.assertEqual(bookmark.title, 'A post')
        self.assertEqual(bookmark.description, 'via Example')
        self.assertTrue(bookmark.private)
        self.assertEqual(list(bookmark.tags.names()), ['starred'])
        self.assertEqual(bookmark.date_added.isoformat(), '2021-03-04T05:06:07+00:00')

    def test_tags_and_date_added_are_optional(self):
        response = self._post(url='https://example.com/post')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(list(Bookmark.objects.get().tags.names()), [])

    def test_returns_200_and_leaves_the_existing_bookmark_unchanged_for_the_same_page(self):
        self._post(url='https://example.com/post', title='First', date_added='2021-03-04T05:06:07Z')

        response = self._post(
            url='http://www.example.com/post/?utm_source=rss',
            title='Second',
            date_added='2026-01-01T00:00:00Z',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['title'], 'First')
        bookmark = Bookmark.objects.get()
        self.assertEqual(bookmark.title, 'First')
        self.assertEqual(bookmark.date_added.year, 2021)

    def test_matches_a_bookmark_created_outside_the_api(self):
        _make_bookmark('https://example.com/post', 'Saved by hand')
        response = self._post(url='https://example.com/post/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Bookmark.objects.count(), 1)

    def test_rejects_a_request_without_a_token(self):
        self.client.credentials()
        response = self._post(url='https://example.com/post')
        self.assertEqual(response.status_code, 401)
        self.assertFalse(Bookmark.objects.exists())

    def test_rejects_a_session_login_without_a_token(self):
        self.client.credentials()
        self.client.force_login(User.objects.get(username='tom'))
        response = self._post(url='https://example.com/post')
        self.assertEqual(response.status_code, 401)

    def test_rejects_an_invalid_url(self):
        response = self._post(url='not a url')
        self.assertEqual(response.status_code, 400)

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_posts_to_slack_by_default(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            self._post(url='https://example.com/post')
            mock_post.assert_called_once()

    @override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test')
    def test_does_not_post_to_slack_when_notify_is_false(self):
        with patch('bookmarks.models.requests.post') as mock_post:
            response = self._post(url='https://example.com/post', notify=False)
            self.assertEqual(response.status_code, 201)
            mock_post.assert_not_called()

    def test_get_is_not_allowed(self):
        response = self.client.get('/api/bookmarks/')
        self.assertEqual(response.status_code, 405)
