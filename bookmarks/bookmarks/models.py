from __future__ import unicode_literals

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.dispatch import receiver
from django.conf import settings

from taggit.managers import TaggableManager

import requests

from .utils import normalize_url


class BookmarkQuerySet(models.QuerySet):
    def for_url(self, url):
        """Bookmarks of the same page as url, oldest first."""
        return self.filter(url_key=normalize_url(url)).order_by('pk')


class BookmarkManager(models.Manager.from_queryset(BookmarkQuerySet)):
    def get_or_create_for_url(self, url, **fields):
        """
        Return (bookmark, created) for the page at url.

        If the page is already bookmarked, the oldest bookmark of it is
        returned unchanged, and fields are ignored. Otherwise a bookmark is
        created from url and fields. Tags are not fields: add them to a
        created bookmark afterwards.
        """
        existing = self.for_url(url).first()
        if existing is not None:
            return existing, False
        try:
            with transaction.atomic():
                return self.create(url=url, **fields), True
        except IntegrityError:
            # Another request bookmarked the same page first. This needs a
            # unique constraint on url_key to happen.
            existing = self.for_url(url).first()
            if existing is None:
                raise
            return existing, False


class Bookmark(models.Model):
    title = models.CharField(max_length=200, blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    date_added = models.DateTimeField(default=timezone.now, blank=True)
    tags = TaggableManager(blank=True)
    private = models.BooleanField(default=False)
    url = models.URLField(max_length=500)
    # normalize_url(url), kept in step by save(). QuerySet.update() and
    # bulk_create() do not call save(), so they must not change url.
    url_key = models.TextField(editable=False, db_index=True, default='')

    objects = BookmarkManager()

    def save(self, *args, **kwargs):
        self.url_key = normalize_url(self.url)
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and 'url' in update_fields:
            kwargs['update_fields'] = set(update_fields) | {'url_key'}
        super().save(*args, **kwargs)

    def clean(self):
        """
        Refuse a URL whose page is already bookmarked.

        Forms and the admin call this; save() does not. A bookmark that
        already shares its page with another (from before this check) can
        still be edited, as long as its URL keeps pointing at that page.
        """
        super().clean()
        if not self.url:
            return
        url_key = normalize_url(self.url)
        if self.pk is not None:
            saved_key = Bookmark.objects.filter(pk=self.pk).values_list(
                'url_key', flat=True).first()
            if saved_key == url_key:
                return
        existing = Bookmark.objects.for_url(self.url).exclude(pk=self.pk).first()
        if existing is not None:
            raise ValidationError({'url': ValidationError(
                'This page is already bookmarked (bookmark %(pk)s, %(title)s).',
                code='duplicate',
                params={'pk': existing.pk, 'title': existing.title or existing.url},
            )})

    def __str__(self):
        return "{}: {} [{}]".format(
            self.pk,
            (self.title or '')[:40],
            self.date_added
        )


@receiver(models.signals.post_save, sender=Bookmark)
def bookmark_pre_save_handler(sender, instance, created, *args, **kwargs):
    # Only run for new items, not updates
    if created:
        if not hasattr(settings, 'SLACK_WEBHOOK_URL'):
            return

        payload = {
            'channel': "#bookmarks-dev",
            'username': "Bookmarks",
            'text': "<{}|{}>\n{}".format(
                instance.url,
                instance.title,
                instance.description,
            ),
            'icon_emoji': ":blue_book:",
            'unfurl_links': True
        }

        try:
            requests.post(settings.SLACK_WEBHOOK_URL, json=payload)
        except:
            return
