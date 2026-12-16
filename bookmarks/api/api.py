from rest_framework import serializers, status
from rest_framework.authentication import TokenAuthentication
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from taggit.serializers import TagListSerializerField, TaggitSerializer
from django.db import transaction
from django.db.models import Count
from bookmarks.models import Bookmark
from taggit.models import Tag


class BookmarkSerializer(TaggitSerializer, serializers.ModelSerializer):
    tags = TagListSerializerField()

    class Meta:
        model = Bookmark
        fields = (
            'title',
            'description',
            'date_added',
            'tags',
            'private',
            'url',
        )


class SaveBookmarkSerializer(serializers.ModelSerializer):
    """The body of POST /api/bookmarks/. Only url is required."""
    tags = TagListSerializerField(required=False)
    notify = serializers.BooleanField(default=True)

    class Meta:
        model = Bookmark
        fields = (
            'url',
            'title',
            'description',
            'date_added',
            'tags',
            'private',
            'notify',
        )
        extra_kwargs = {
            # Feed titles can be longer than the field: shorten them in
            # validate_title instead of refusing the bookmark.
            'title': {'max_length': None},
        }

    def validate_title(self, title):
        limit = Bookmark._meta.get_field('title').max_length
        if title and len(title) > limit:
            title = title[:limit - 1].rstrip() + '\u2026'
        return title


class TagSerializer(serializers.ModelSerializer):
    num_items = serializers.IntegerField()

    class Meta:
        model = Tag
        fields = [
            'name',
            'slug',
            'num_items',
        ]


class API_Bookmarks(ListAPIView):
    queryset = Bookmark.objects.filter(private=False)
    serializer_class = BookmarkSerializer


class API_RecentBookmarks(ListAPIView):
    queryset = Bookmark.objects.filter(private=False).order_by('-date_added')[:10]
    serializer_class = BookmarkSerializer
    
    def get(self, *args, **kwargs):
        response = super().get(*args, **kwargs)
        response['Access-Control-Allow-Origin'] = "*"
        return response


class API_Tags(ListAPIView):
    queryset = Tag.objects.all().order_by('name').annotate(
        num_items=Count('taggit_taggeditem_items')
    )
    serializer_class = TagSerializer


class API_SaveBookmark(APIView):
    """
    Bookmark a page, unless it is already bookmarked.

    Returns 201 with the new bookmark, or 200 with the existing bookmark of
    the same page, unchanged: the first save wins, including its date_added.
    Only token authentication is accepted.
    """
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SaveBookmarkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = dict(serializer.validated_data)
        url = fields.pop('url')
        tags = fields.pop('tags', [])
        notify = fields.pop('notify')

        with transaction.atomic():
            bookmark, created = Bookmark.objects.get_or_create_for_url(
                url, notify=notify, **fields)
            if created and tags:
                bookmark.tags.add(*tags)

        return Response(
            BookmarkSerializer(bookmark).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
