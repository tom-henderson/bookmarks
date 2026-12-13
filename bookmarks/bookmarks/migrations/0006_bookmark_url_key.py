from collections import defaultdict

from django.db import migrations, models

from bookmarks.utils import normalize_url


def backfill_url_key(apps, schema_editor):
    Bookmark = apps.get_model('bookmarks', 'Bookmark')
    groups = defaultdict(list)
    for bookmark in Bookmark.objects.only('pk', 'url').iterator():
        bookmark.url_key = normalize_url(bookmark.url)
        bookmark.save(update_fields=['url_key'])
        groups[bookmark.url_key].append(bookmark.pk)

    duplicates = {key: pks for key, pks in groups.items() if len(pks) > 1}
    if duplicates:
        print('\n  {} URLs are bookmarked more than once:'.format(len(duplicates)))
        for key, pks in sorted(duplicates.items()):
            print('    {} -> bookmark ids {}'.format(key, pks))


class Migration(migrations.Migration):
    dependencies = [
        ('bookmarks', '0005_normalize_date_added_format'),
    ]
    operations = [
        migrations.AddField(
            model_name='bookmark',
            name='url_key',
            field=models.CharField(db_index=True, default='', editable=False, max_length=500),
        ),
        migrations.RunPython(backfill_url_key, migrations.RunPython.noop),
    ]
