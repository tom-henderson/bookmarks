from collections import defaultdict

from django.db import migrations, models

from bookmarks.utils import normalize_url


def refresh_and_check_url_keys(apps, schema_editor):
    """
    Work out every bookmark's url_key with the current normalize_url().
    If any page is bookmarked more than once, stop before changing anything
    and name the pages to clean up. Otherwise save the keys that changed.
    """
    Bookmark = apps.get_model('bookmarks', 'Bookmark')
    pages = defaultdict(list)
    stale = []
    for bookmark in Bookmark.objects.only('pk', 'url', 'url_key').iterator():
        url_key = normalize_url(bookmark.url)
        pages[url_key].append(bookmark.pk)
        if bookmark.url_key != url_key:
            bookmark.url_key = url_key
            stale.append(bookmark)

    duplicates = sorted(key for key, pks in pages.items() if len(pks) > 1)
    if duplicates:
        raise RuntimeError(
            'Some pages are bookmarked more than once, so url_key cannot be '
            'made unique. Delete the extra bookmarks (list them with '
            '`manage.py findduplicates`) and migrate again. Pages: '
            + ', '.join(duplicates)
        )
    Bookmark.objects.bulk_update(stale, ['url_key'], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ("bookmarks", "0006_bookmark_url_key"),
    ]

    operations = [
        migrations.RunPython(refresh_and_check_url_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="bookmark",
            name="url_key",
            field=models.TextField(editable=False, unique=True),
        ),
    ]
