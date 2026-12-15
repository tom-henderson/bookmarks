from collections import defaultdict

from django.core.management.base import BaseCommand

from bookmarks.models import Bookmark
from bookmarks.utils import normalize_url


class Command(BaseCommand):
    help = (
        "List bookmarks that point at the same page as another bookmark, "
        "using the current normalize_url() rather than the stored url_key. "
        "Run it before changing normalize_url(): any page it lists would "
        "stop the next migration that refreshes url_key. Nothing is changed."
    )

    def handle(self, *args, **options):
        pages = defaultdict(list)
        for bookmark in Bookmark.objects.order_by('pk'):
            pages[normalize_url(bookmark.url)].append(bookmark)

        groups = 0
        for key, bookmarks in sorted(pages.items()):
            if len(bookmarks) < 2:
                continue
            groups += 1
            self.stdout.write(key)
            for bookmark in bookmarks:
                self.stdout.write('  {}  {:%Y-%m-%d}  {}  {}'.format(
                    bookmark.pk,
                    bookmark.date_added,
                    bookmark.url,
                    bookmark.title or '',
                ))

        if groups:
            self.stdout.write('{} pages are bookmarked more than once.'.format(groups))
        else:
            self.stdout.write('No page is bookmarked more than once.')
