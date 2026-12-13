from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from bookmarks.models import Bookmark


FRESHRSS_ENV = {
    'FRESHRSS_URL': 'https://rss.example.com/',
    'FRESHRSS_USER': 'tom',
    'FRESHRSS_API_PASSWORD': 'secret',
}


def _item(url, title='Title', feed='Example Feed', link_key='canonical'):
    return {
        'id': 'tag:google.com,2005:reader/item/1',
        'title': title,
        link_key: [{'href': url}],
        'origin': {'title': feed},
    }


def _response(status_code=200, text='', json_data=None):
    response = MagicMock(status_code=status_code, text=text)
    response.json.return_value = json_data
    return response


@patch.dict('os.environ', FRESHRSS_ENV)
@patch('bookmarks.management.commands.reconcilefreshrss.requests')
class ReconcileFreshRSSTests(TestCase):
    def _run(self, mock_requests, pages, *args):
        mock_requests.post.return_value = _response(text='SID=a\nLSID=b\nAuth=token123\n')
        mock_requests.get.side_effect = [_response(json_data=page) for page in pages]
        out = StringIO()
        call_command('reconcilefreshrss', *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_reports_starred_items_without_a_bookmark_and_creates_nothing(self, mock_requests):
        Bookmark.objects.create(url='https://example.com/kept')
        output = self._run(mock_requests, [{'items': [
            _item('http://www.example.com/kept/'),
            _item('https://example.com/missing', title='Missing post'),
        ]}])

        self.assertIn('https://example.com/missing  Missing post', output)
        self.assertNotIn('kept', output)
        self.assertIn('2 starred, 1 without a bookmark', output)
        self.assertEqual(Bookmark.objects.count(), 1)

    def test_logs_in_and_reads_the_starred_stream(self, mock_requests):
        self._run(mock_requests, [{'items': []}])

        login_url = mock_requests.post.call_args[0][0]
        self.assertEqual(login_url, 'https://rss.example.com/api/greader.php/accounts/ClientLogin')
        self.assertEqual(mock_requests.post.call_args[1]['data'], {'Email': 'tom', 'Passwd': 'secret'})
        stream_url = mock_requests.get.call_args[0][0]
        self.assertTrue(stream_url.endswith('/reader/api/0/stream/contents/user/-/state/com.google/starred'))
        self.assertEqual(
            mock_requests.get.call_args[1]['headers'],
            {'Authorization': 'GoogleLogin auth=token123'},
        )

    def test_follows_continuation_pages(self, mock_requests):
        output = self._run(mock_requests, [
            {'items': [_item('https://example.com/1')], 'continuation': 'next'},
            {'items': [_item('https://example.com/2', link_key='alternate')]},
        ])

        self.assertEqual(mock_requests.get.call_args_list[1][1]['params']['c'], 'next')
        self.assertIn('2 starred, 2 without a bookmark', output)

    def test_apply_creates_missing_bookmarks_tagged_as_approximate_without_slack(self, mock_requests):
        with override_settings(SLACK_WEBHOOK_URL='https://hooks.slack.com/test'), \
                patch('bookmarks.models.requests.post') as slack_post:
            self._run(mock_requests, [{'items': [_item('https://example.com/missing')]}], '--apply')
            slack_post.assert_not_called()

        bookmark = Bookmark.objects.get()
        self.assertEqual(bookmark.url, 'https://example.com/missing')
        self.assertEqual(bookmark.description, 'via Example Feed')
        self.assertFalse(bookmark.private)
        self.assertEqual(sorted(bookmark.tags.names()), ['star-date-approx', 'starred'])

    def test_apply_twice_creates_each_bookmark_once(self, mock_requests):
        page = {'items': [_item('https://example.com/a'), _item('https://example.com/a/')]}
        self._run(mock_requests, [page], '--apply')
        output = self._run(mock_requests, [page], '--apply')

        self.assertEqual(Bookmark.objects.count(), 1)
        self.assertIn('2 starred, 0 without a bookmark', output)

    def test_failed_login_raises(self, mock_requests):
        mock_requests.post.return_value = _response(status_code=401)
        with self.assertRaisesMessage(CommandError, 'HTTP 401'):
            call_command('reconcilefreshrss', stdout=StringIO())

    def test_missing_settings_raise(self, mock_requests):
        with patch.dict('os.environ', {'FRESHRSS_URL': ''}):
            with self.assertRaisesMessage(CommandError, 'FRESHRSS_URL'):
                call_command('reconcilefreshrss', stdout=StringIO())
