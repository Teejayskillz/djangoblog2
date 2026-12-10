 # core/context_processors.py
from .models import Post, Category
from taggit.models import Tag, TaggedItem # Import TaggedItem
from django.db.models import Count, Q # Ensure Q is imported for filtering
from django.utils import timezone
from datetime import timedelta
from django.conf import settings
from django.core.cache import cache


def _cache_seconds(name, default):
    return int(getattr(settings, name, default))


def global_sidebar_context(request):
    """
    Context processor to add trending, recent, and popular tags to all templates.

    Runs on every public page, so the computed lists are cached briefly: the
    popular-tag aggregation is the most expensive query on the site and does not
    need to be recomputed per request.
    """
    cache_key = 'cc:sidebar:v1'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    trending_posts = []
    recent_posts = []
    popular_tags = []

    # Fetch Trending Posts
    try:
        trending_category = Category.objects.get(name='Trending')
        trending_posts = list(Post.objects.filter(
            is_published=True,
            category=trending_category
        ).only('id', 'title', 'slug', 'thumbnail', 'category_id')
          .select_related('category').order_by('-published_date')[:3])
    except Category.DoesNotExist:
        pass

    # Fetch Recent Posts
    recent_posts = list(Post.objects.filter(
        is_published=True
    ).only('id', 'title', 'slug', 'thumbnail', 'category_id')
        .select_related('category').order_by('-published_date')[:10])

    # Corrected way to Fetch Popular Tags
    # 1. Get the IDs of published posts.
    published_post_ids = Post.objects.filter(is_published=True).values_list('id', flat=True)

    # 2. Filter TaggedItem instances that relate to these published posts AND content type for Post.
    # We need to explicitly specify the content_type, which requires importing ContentType
    from django.contrib.contenttypes.models import ContentType
    post_content_type = ContentType.objects.get_for_model(Post)

    popular_tags = list(Tag.objects.filter(
        taggit_taggeditem_items__object_id__in=published_post_ids, # TaggedItem's object_id is in published post IDs
        taggit_taggeditem_items__content_type=post_content_type # And the content type matches Post
    ).annotate(
        num_times=Count('taggit_taggeditem_items')
    ).order_by(
        '-num_times'
    )[:10])

    data = {
        'trending_posts': trending_posts,
        'recent_posts': recent_posts,
        'popular_tags': popular_tags,
    }
    cache.set(cache_key, data, _cache_seconds('SIDEBAR_CACHE_SECONDS', 120))
    return data

    
   

def trending_posts_processor(request):
    """
    Context processor to add trending posts to the context of every request.

    Cached per time frame: this runs on every page and the ordering by `views`
    is not worth two queries per request.
    """
    time_frame = request.GET.get('time', '7days') # Get 'time' parameter from URL
    if time_frame not in ('24hrs', '7days'):
        time_frame = '7days'

    cache_key = f'cc:trending:{time_frame}:v1'
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    if time_frame == '24hrs':
        time_threshold = timezone.now() - timedelta(hours=24)
    else: # Default or '7days'
        time_threshold = timezone.now() - timedelta(days=7)

    trending_posts = list(Post.objects.filter(
        is_published=True,
        published_date__gte=time_threshold # Posts published within the timeframe
    ).only('id', 'title', 'slug', 'thumbnail', 'views', 'category_id')
        .select_related('category').order_by('-views')[:10])

    data = {
        'trending_posts': trending_posts,
        'selected_time_frame': time_frame,
    }
    cache.set(cache_key, data, _cache_seconds('TRENDING_CACHE_SECONDS', 120))
    return data



# Views whose ?page= parameter paginates *different content* (post lists), so
# each page keeps a self-referencing canonical. Post detail pages use
# ?comments_page= instead, so a stray ?page= there cannot change the canonical.
LIST_PAGINATED_URL_NAMES = {'home', 'category', 'tag_detail', 'search'}


def site_meta(request):
    """
    Canonical URL + site-wide SEO defaults, available to every template.

    Canonicals are built from settings.SITE_URL (never from the request host)
    and never contain the query string, except for list pagination where each
    page is a distinct set of posts.
    """
    from .models import SiteSetting
    from .seo import (
        DEFAULT_DESCRIPTION,
        absolute_url,
        build_site_json_ld,
        default_social_image,
        format_title,
        json_ld_text,
        site_root,
    )

    canonical_url = absolute_url(request.path) or request.path

    resolver_match = getattr(request, 'resolver_match', None)
    url_name = getattr(resolver_match, 'url_name', None)
    page = (request.GET.get('page') or '').strip()
    if url_name in LIST_PAGINATED_URL_NAMES and page.isdigit() and page != '1':
        canonical_url = f'{canonical_url}?page={page}'

    is_search = url_name == 'search' or bool((request.GET.get('q') or '').strip())

    site_setting = SiteSetting.get_settings()
    site_name = getattr(settings, 'SEO_SITE_NAME', site_setting.site_name)
    tagline = site_setting.tagline
    default_title = format_title(site_name)
    default_description = getattr(settings, 'SEO_DEFAULT_DESCRIPTION', DEFAULT_DESCRIPTION)
    social_image = default_social_image()
    sitewide_noindex = bool(getattr(settings, 'SEO_NOINDEX', False))
    noindex = sitewide_noindex or is_search or url_name in {
        'media_list', 'media_detail', 'download_quality', 'download_subtitle',
        'login', 'register', 'activate', 'password_reset', 'password_reset_done',
        'password_reset_confirm', 'password_reset_complete',
    }

    return {
        'post': None,
        'page': None,
        'site_url': site_root(),
        'site_name': site_name,
        'site_tagline': tagline,
        'canonical_url': canonical_url,
        'meta_description': default_description,
        'default_meta_description': default_description,
        'default_social_image': social_image,
        'thumbnail_absolute_url': social_image,
        'site_json_ld': json_ld_text(build_site_json_ld()),
        'is_search_page': is_search,
        'seo_page_title': default_title,
        'seo_meta_description': default_description,
        'seo_social_title': default_title,
        'seo_social_description': default_description,
        'seo_social_image': social_image,
        'seo_robots': (
            'noindex, nofollow' if sitewide_noindex
            else 'noindex, follow' if noindex
            else 'index, follow'
        ),
        'seo_nofollow': sitewide_noindex,
        'seo_noindex_all': sitewide_noindex,
        'seo_twitter_handle': getattr(settings, 'SEO_TWITTER_HANDLE', ''),
    }
