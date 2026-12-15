from django.db import migrations, models

from bookmarks.utils import normalize_url


def backfill_url_key(apps, schema_editor):
    """
    Set url_key on every existing bookmark.

    Bookmarks that share a page are left as they are: list them with
    `manage.py findduplicates`.
    """
    Bookmark = apps.get_model('bookmarks', 'Bookmark')
    batch = []
    for bookmark in Bookmark.objects.only('pk', 'url').iterator():
        bookmark.url_key = normalize_url(bookmark.url)
        batch.append(bookmark)
        if len(batch) >= 500:
            Bookmark.objects.bulk_update(batch, ['url_key'])
            batch = []
    Bookmark.objects.bulk_update(batch, ['url_key'])


class Migration(migrations.Migration):

    dependencies = [
        ("bookmarks", "0005_normalize_date_added_format"),
    ]

    operations = [
        migrations.AddField(
            model_name="bookmark",
            name="url_key",
            field=models.TextField(db_index=True, default="", editable=False),
        ),
        migrations.RunPython(backfill_url_key, migrations.RunPython.noop),
    ]
