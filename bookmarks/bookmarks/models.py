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
    def get_or_create_for_url(self, url, notify=True, **fields):
        """
        Return (bookmark, created) for the page at url.

        If the page is already bookmarked, that bookmark is returned
        unchanged, and fields are ignored. Otherwise a bookmark is created
        from url and fields, and posted to Slack unless notify is false.
        Tags are not fields: add them to a created bookmark afterwards.
        """
        existing = self.for_url(url).first()
        if existing is not None:
            return existing, False
        try:
            with transaction.atomic():
                bookmark = self.model(url=url, **fields)
                bookmark.notify = notify
                bookmark.save(force_insert=True, using=self.db)
                return bookmark, True
        except IntegrityError:
            # Another request bookmarked the same page between the lookup
            # and the insert, and the unique url_key refused this one.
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
    # normalize_url(url), kept in step by save(). It is unique, so a page can
    # be bookmarked only once. QuerySet.update() and bulk_create() do not call
    # save(), so they must not change url.
    url_key = models.TextField(editable=False, unique=True)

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

        Forms and the admin call this, so they show an error instead of
        failing on the unique url_key when the bookmark is saved.
        """
        super().clean()
        if not self.url:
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
        # Set notify = False on a new bookmark to save it without a post.
        if not getattr(instance, 'notify', True):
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
