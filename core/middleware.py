from django.middleware.common import CommonMiddleware
from django.urls import Resolver404, resolve


class PublicContentCommonMiddleware(CommonMiddleware):
    """Keep canonical slash redirects, but don't redirect unknown content."""

    def should_redirect_with_slash(self, request):
        if not super().should_redirect_with_slash(request):
            return False

        try:
            match = resolve(
                f'{request.path_info}/',
                getattr(request, 'urlconf', None),
            )
        except Resolver404:
            return True

        return not self._is_missing_public_content(match)

    @staticmethod
    def _is_missing_public_content(match):
        from .models import Category, Page, PageSlugRedirect, Post, PostSlugRedirect

        if match.url_name == 'page_view':
            slug = match.kwargs['slug']
            return not (
                Page.objects.filter(slug=slug, is_published=True).exists()
                or PageSlugRedirect.objects.filter(
                    old_slug=slug,
                    page__is_published=True,
                ).exists()
            )

        if match.url_name == 'post_detail':
            slug = match.kwargs['slug']
            return not (
                Post.objects.filter(slug=slug, is_published=True).exists()
                or PostSlugRedirect.objects.filter(
                    old_slug=slug,
                    post__is_published=True,
                ).exists()
            )

        if match.url_name == 'category':
            return not Category.objects.filter(slug=match.kwargs['slug']).exists()

        return False
