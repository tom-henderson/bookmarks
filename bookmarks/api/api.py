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
from bookmarks.utils import normalize_url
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


class BookmarkSaveSerializer(BookmarkSerializer):
    tags = TagListSerializerField(required=False)
    notify = serializers.BooleanField(write_only=True, default=True)

    class Meta(BookmarkSerializer.Meta):
        fields = BookmarkSerializer.Meta.fields + ('notify',)

    def create(self, validated_data):
        tags, validated_data = self._pop_tags(validated_data)
        notify = validated_data.pop('notify')
        bookmark = Bookmark(**validated_data)
        bookmark.skip_notify = not notify
        bookmark.save()
        return self._save_tags(bookmark, tags)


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
    Create a bookmark unless one already exists for the same page.

    Returns 201 with the new bookmark, or 200 with the existing bookmark
    unchanged. Two URLs are the same page when normalize_url gives the
    same key.
    """
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = BookmarkSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        url_key = normalize_url(serializer.validated_data['url'])

        with transaction.atomic():
            existing = Bookmark.objects.filter(url_key=url_key).order_by('pk').first()
            if existing is not None:
                return Response(BookmarkSerializer(existing).data, status=status.HTTP_200_OK)
            bookmark = serializer.save()

        return Response(BookmarkSerializer(bookmark).data, status=status.HTTP_201_CREATED)
