from urllib.parse import urlparse

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.contrib.sites.models import Site
from django.db.models import Count, Q
from django.urls import reverse

from core.models import Category, MyCustomTag, Page, Post


class CanonicalSitemap(Sitemap):
    protocol = 'https'

    def get_urls(self, page=1, site=None, protocol=None):
        domain = urlparse(getattr(settings, 'SITE_URL', '')).netloc
        canonical_site = Site(domain=domain or getattr(site, 'domain', ''), name=settings.SEO_SITE_NAME)
        return super().get_urls(page=page, site=canonical_site, protocol='https')


class PostSitemap(CanonicalSitemap):
    changefreq = 'weekly'
    priority = 0.9

    def items(self):
        if settings.SEO_NOINDEX:
            return Post.objects.none()
        return Post.objects.filter(
            is_published=True,
            noindex=False,
            is_password_protected=False,
            category__isnull=False,
        ).order_by('-published_date')

    def lastmod(self, obj):
        return obj.updated_at or obj.published_date


class CategorySitemap(CanonicalSitemap):
    changefreq = 'weekly'
    priority = 0.7

    def items(self):
        if settings.SEO_NOINDEX:
            return Category.objects.none()
        return Category.objects.annotate(
            num_posts=Count('post', filter=Q(
                post__is_published=True, post__noindex=False, post__is_password_protected=False
            ))
        ).filter(
            noindex=False, num_posts__gte=settings.SEO_MIN_ARCHIVE_POSTS
        ).order_by('name')

    def lastmod(self, obj):
        return obj.post_set.filter(
            is_published=True, noindex=False, is_password_protected=False
        ).latest('updated_at').updated_at


class TagSitemap(CanonicalSitemap):
    changefreq = 'weekly'
    priority = 0.5

    def items(self):
        if settings.SEO_NOINDEX:
            return MyCustomTag.objects.none()
        published_ids = Post.objects.filter(
            is_published=True, noindex=False, is_password_protected=False
        ).values_list('id', flat=True)
        return MyCustomTag.objects.filter(
            id__in=Post.objects.filter(
                is_published=True, noindex=False, is_password_protected=False
            ).values_list('tags', flat=True)
        ).annotate(
            num_posts=Count(
                'taggit_taggeditem_items__object_id',
                distinct=True,
                filter=Q(
                    taggit_taggeditem_items__content_type__app_label='core',
                    taggit_taggeditem_items__content_type__model='post',
                    taggit_taggeditem_items__object_id__in=published_ids,
                ),
            )
        ).filter(num_posts__gte=settings.SEO_MIN_ARCHIVE_POSTS).order_by('name')

    def lastmod(self, obj):
        return Post.objects.filter(
            is_published=True, noindex=False, is_password_protected=False, tags__in=[obj]
        ).latest('updated_at').updated_at


class PageSitemap(CanonicalSitemap):
    changefreq = 'monthly'
    priority = 0.6

    def items(self):
        if settings.SEO_NOINDEX:
            return Page.objects.none()
        return Page.objects.filter(is_published=True, noindex=False).order_by('slug')

    def lastmod(self, obj):
        return obj.published_date


class StaticViewSitemap(CanonicalSitemap):
    priority = 0.8
    changefreq = 'daily'

    def items(self):
        return [] if settings.SEO_NOINDEX else ['home']

    def location(self, item):
        return reverse(item)
