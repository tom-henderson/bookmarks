from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookmarks.models import Bookmark


class BookmarkAdminPrivateFilterTests(TestCase):
    def setUp(self):
        self.client.force_login(
            User.objects.create_superuser('admin', 'admin@example.com', 'password'))
        self.public = Bookmark.objects.create(url='https://public.example.com', title='Public')
        self.private = Bookmark.objects.create(
            url='https://private.example.com', title='Private', private=True)

    def _listed(self, query=''):
        response = self.client.get(reverse('admin:bookmarks_bookmark_changelist') + query)
        self.assertEqual(response.status_code, 200)
        return list(response.context['cl'].queryset)

    def test_filter_is_offered(self):
        response = self.client.get(reverse('admin:bookmarks_bookmark_changelist'))
        self.assertContains(response, '?private__exact=1')

    def test_unfiltered_lists_both(self):
        self.assertCountEqual(self._listed(), [self.public, self.private])

    def test_private_only(self):
        self.assertEqual(self._listed('?private__exact=1'), [self.private])

    def test_public_only(self):
        self.assertEqual(self._listed('?private__exact=0'), [self.public])
