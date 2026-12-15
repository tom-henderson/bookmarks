from datetime import datetime
from django.core.management.base import BaseCommand, CommandError
from bookmarks.models import Bookmark

import json


class Command(BaseCommand):
    def log_message(self, message):
        self.stdout.write(
            u"[{}] {}".format(
                datetime.now(),
                message,
            )
        )

    def add_arguments(self, parser):
        parser.add_argument('path')

    def handle(self, *args, **options):
        with open(options['path'], 'r') as file:
            data = json.load(file)

        self.log_message(
            u"Found {} bookmarks".format(len(data))
        )

        skipped = 0
        for bookmark in data:
            b, created = Bookmark.objects.get_or_create_for_url(
                bookmark['url'],
                title=bookmark['title'],
                description=bookmark['description'],
                date_added=bookmark['date_added'],
                private=bookmark['private'],
            )
            if not created:
                skipped += 1
                self.log_message(u"{} (already bookmarked as {})".format(
                    bookmark['title'], b.pk))
                continue
            self.log_message(u"{}".format(bookmark['title']))
            for tag in bookmark['tags']:
                b.tags.add(tag)

        if skipped:
            self.log_message(
                u"Skipped {} bookmarks of pages that were already bookmarked".format(skipped)
            )
