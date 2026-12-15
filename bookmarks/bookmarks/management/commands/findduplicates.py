from django.core.management.base import BaseCommand
from django.db.models import Count

from bookmarks.models import Bookmark


class Command(BaseCommand):
    help = (
        "List bookmarks that point at the same page as another bookmark. "
        "Nothing is changed."
    )

    def handle(self, *args, **options):
        keys = (
            Bookmark.objects.values('url_key')
            .annotate(count=Count('pk'))
            .filter(count__gt=1)
            .order_by('url_key')
            .values_list('url_key', flat=True)
        )
        groups = 0
        for key in keys:
            groups += 1
            self.stdout.write(key)
            for bookmark in Bookmark.objects.filter(url_key=key).order_by('pk'):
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
