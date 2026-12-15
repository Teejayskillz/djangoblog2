import hashlib
import logging
import secrets

from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.views.generic import ListView, DetailView
from .models import (
    Post, PostRating, PostSlugRedirect, PageSlugRedirect, Category, Comment,
    HomepageSection, DownloadQuality, Subtitle, Media, Page,
)
from .forms import CommentForm, PasswordForm
from .comments import (
    build_comment_threads,
    can_post_comment,
    comments_per_page,
    create_comment,
    visible_comments,
)
from .seo import (
    absolute_url,
    build_article_json_ld,
    build_breadcrumb_json_ld,
    default_social_image,
    format_title,
    json_ld_text,
    post_meta_description,
)
from django.db.models import Q
from django.core.paginator import Paginator
from django.http import Http404, HttpResponseBase, HttpResponseRedirect, JsonResponse
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.views import redirect_to_login
from django.views.decorators.cache import never_cache
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, F
from django.utils.formats import date_format
from django.views.decorators.http import require_POST

from controlcenter.throttle import check_rate_limit
from controlcenter.traffic import accepts_html, bot_claim, get_client_ip, visitor_hash
from controlcenter.middleware import record_issue
from core.antispam import (
    looks_like_link_spam,
    make_form_token,
    turnstile_widget,
    validate_form_token,
    verify_turnstile,
)
from core.auth_views import rate_limited_response

logger = logging.getLogger(__name__)
POST_RATING_COOKIE_NAME = 'post_rating_voter'


def custom_404(request, exception):
    """Render the branded not-found page with a real HTTP 404 response."""
    return render(request, '404.html', {
        'page_title': 'Page not found',
        'seo_page_title': '404 Not Found | NZDWorld',
        'meta_description': "The page you're looking for could not be found.",
        'canonical_url': '',
    }, status=404)


def _client_key(request):
    """Rate-limit key: prefer the account, fall back to the client IP."""
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        return f'u{user.pk}'
    return get_client_ip(request)


def _track_post_view(request, post):
    user = getattr(request, 'user', None)
    if user and user.is_staff:
        return

    user_agent = (request.META.get('HTTP_USER_AGENT') or '')[:300]
    if not user_agent or bot_claim(user_agent) or not accepts_html(request):
        return

    window = int(getattr(settings, 'POST_VIEW_DEDUPE_SECONDS', 1800))
    cache_key = None
    try:
        if window > 0:
            visitor_id = visitor_hash(get_client_ip(request), user_agent)
            cache_key = f'post-view:{post.pk}:{visitor_id}'
            if not cache.add(cache_key, True, timeout=window):
                return

        updated = Post.objects.filter(pk=post.pk).update(views=F('views') + 1)
        if not updated:
            return
    except Exception:
        logger.exception('Post view tracking failed for post %s', post.pk)
        record_issue('post_view_tracking_error', str(post.pk))


def _rating_cookie_token(request):
    token = request.COOKIES.get(POST_RATING_COOKIE_NAME, '')
    if 40 <= len(token) <= 100 and token.isascii():
        return token
    return ''


from taggit.models import Tag 
from django.utils.http import urlsafe_base64_decode
from django.utils.encoding import force_str
from django.contrib.auth.models import User
from .tokens import account_activation_token

from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.db.models import Q
from django.conf import settings
from django.contrib.auth.decorators import user_passes_test
from django.contrib import messages
from io import TextIOWrapper
import csv
from .models import Subscriber
from django.contrib.auth import authenticate, login, logout
from .forms import CustomUserCreationForm  
from django.contrib.sites.shortcuts import get_current_site
from django.template.loader import render_to_string
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes
from django.core.mail import send_mail
from django.conf import settings
from .tokens import account_activation_token

from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags

def register(request):
    if request.user.is_authenticated:
        return redirect('home')
    
    if request.method == 'POST':
        # Abuse protection: registration sends email, so cap it per IP.
        limit = check_rate_limit('register', get_client_ip(request), request)
        if not limit.allowed:
            return rate_limited_response(request, limit, 'register')

        human_ok, _reason = verify_turnstile(request)
        if not human_ok:
            messages.error(request, 'Human verification failed. Please try again.')
            return render(request, 'registration/register.html', {
                'form': CustomUserCreationForm(request.POST),
            })

        form = CustomUserCreationForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.is_active = False  # Deactivate until email verification
            user.save()
            
            # Send verification email
            current_site = get_current_site(request)
            mail_subject = 'Activate your account'
            html_message = render_to_string('registration/account_activation_email.html', {
                'user': user,
                'domain': current_site.domain,
                'uid': urlsafe_base64_encode(force_bytes(user.pk)),
                'token': account_activation_token.make_token(user),
            })
            plain_message = strip_tags(html_message)  # fallback for non-HTML clients
            
            email = EmailMultiAlternatives(
                mail_subject,
                plain_message,                    # plain text version
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
            )
            email.attach_alternative(html_message, "text/html")  # ← KEY LINE
            email.send(fail_silently=False)
            
            messages.success(request, 'Please confirm your email address to complete registration.')
            return redirect('login')
    else:
        form = CustomUserCreationForm()
    
    return render(request, 'registration/register.html', {'form': form})


def activate(request, uidb64, token):
    """
    Activate user account via email link
    """
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None
    
    if user is not None and account_activation_token.check_token(user, token):
        user.is_active = True
        user.save()
        login(request, user)  # Log the user in after activation
        messages.success(request, 'Your account has been activated successfully! Welcome aboard! 🎉')
        return redirect('home')
    else:
        messages.error(request, 'Activation link is invalid or has expired. Please contact support.')
        return redirect('register')

    
def custom_login(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        user = authenticate(request, username=username, password=password)
        
        if user is not None:
            login(request, user)
            messages.success(request, f'Welcome back, {user.username}!')
            next_url = request.POST.get('next', 'home')
            return redirect(next_url)
        else:
            messages.error(request, 'Invalid username or password.')
    
    return render(request, 'registration/login.html')


def wordpress_redirect_view(request, year, month, day, slug):
    """
    Redirects old WordPress URLs like /2025/07/25/post-slug/
    to the new Django structure like /movies/post-slug/.
    """
    # Construct the new URL path
    new_path = f'/movies/{slug}/'

    # Issue a permanent redirect (HTTP 301)
    return redirect(new_path, permanent=True)

    
def home(request):
    # Get all active homepage sections (prefetch categories: previously this was
    # 2 extra queries per section, i.e. an N+1 on the busiest page of the site).
    sections = list(HomepageSection.objects.filter(enabled=True).prefetch_related('categories'))
    
    # Prepare section data
    section_data = []
    all_section_category_ids = []
    for section in sections:
        category_ids = [category.pk for category in section.categories.all()]
        all_section_category_ids.extend(category_ids)
        posts = Post.objects.filter(
            is_published=True,
            category_id__in=category_ids
        ).only(
            'id', 'title', 'slug', 'thumbnail', 'category_id'
        ).select_related('category').order_by('-published_date')[:6]  # 6 posts per section
        
        section_data.append({
            'title': section.title,
            'posts': posts,
            'id': section.id
        })
    
    # Get all other recent posts not in sections for pagination
    section_categories = all_section_category_ids
    other_posts_queryset = Post.objects.filter(
        is_published=True
    ).exclude(
        category__in=section_categories
    ).order_by('-published_date')
    
    # Handle search functionality
    query = request.GET.get('q')
    if query:
        other_posts_queryset = other_posts_queryset.filter(
            Q(title__icontains=query) | 
            Q(content__icontains=query) |
            Q(category__name__icontains=query) |
            Q(tags__name__icontains=query)  # Add this if you have tags
        ).distinct()
    
    # Set up pagination
    posts_per_page = 12  # Adjust this number as needed
    paginator = Paginator(other_posts_queryset, posts_per_page)
    
    page_number = request.GET.get('page', 1)
    try:
        page_obj = paginator.page(page_number)
    except PageNotAnInteger:
        # If page is not an integer, deliver first page
        page_obj = paginator.page(1)
    except EmptyPage:
        # If page is out of range, deliver last page
        page_obj = paginator.page(paginator.num_pages)
    
    # Fetch latest published sports streaming matches for homepage
    from sports.models import SportsMatch
    sports_matches = SportsMatch.objects.filter(is_published=True).order_by('-is_featured', '-match_date', '-created_at')[:6]

    context = {
        'sections': section_data,
        'sports_matches': sports_matches,
        'page_obj': page_obj,  # Replace other_posts with page_obj
        'query': query,  # Pass search query to template
        'total_posts': paginator.count,  # Total number of posts
    }
    return render(request, 'core/home.html', context)

class CategoryView(ListView):
    model = Post
    template_name = 'core/category.html'
    paginate_by = 12
    context_object_name = 'posts'
    slug_url_kwarg = 'slug'  # Explicitly define the slug parameter name
    
    def get_queryset(self):
        # Optimized query with select_related and prefetch_related
        return Post.objects.filter(
            category__slug=self.kwargs[self.slug_url_kwarg],
            is_published=True
        ).select_related('category', 'author')\
         .prefetch_related('tags', 'qualities', 'subtitles')\
         .order_by('-published_date')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        category_slug = self.kwargs[self.slug_url_kwarg]
        
        # Get category with one query and add to context
        context['category'] = get_object_or_404(
            Category.objects.only(
                'name', 'slug', 'description', 'seo_title', 'seo_description', 'noindex'
            ),
            slug=category_slug
        )
        
        # Add additional context you might need
        context['page_title'] = f"Posts in {context['category'].name}"
        context['meta_description'] = f"Browse all posts in {context['category'].name} category"
        context['seo_robots'] = (
            'noindex, follow'
            if (
                getattr(settings, 'SEO_NOINDEX', False)
                or context['category'].noindex
                or context['page_obj'].paginator.count < settings.SEO_MIN_ARCHIVE_POSTS
            )
            else 'index, follow'
        )
        context['seo_page_title'] = format_title(
            context['category'].seo_title or f"{context['category'].name} - Watch & Download"
        )
        context['meta_description'] = context['category'].seo_description or context['meta_description']
        
        return context

from django.shortcuts import get_object_or_404, render, redirect
from django.views.generic import DetailView
from django.conf import settings

class PostDetailView(DetailView):
    model = Post
    template_name = 'core/post_detail.html'
    context_object_name = 'post'

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()

        # get_object() may return a redirect (wrong category slug) or raise 404.
        if isinstance(self.object, HttpResponseBase):
            return self.object

        if self.object.is_password_protected:
            session_key = f'post_{self.object.id}_access'  # ✅ safer than slug

            # If not unlocked yet
            if not request.session.get(session_key):
                # ✅ Only handle password submission if password field exists
                is_password_submit = (
                    request.method == 'POST' and (
                        'password' in request.POST or
                        'post_password' in request.POST
                    )
                )

                if is_password_submit:
                    form = PasswordForm(request.POST)
                    if form.is_valid():
                        if self.object.check_password(form.cleaned_data['password']):
                            request.session[session_key] = True
                            # ✅ redirect to GET to avoid resubmission issues
                            return redirect(self.object.get_absolute_url())
                        else:
                            return render(request, 'core/password_form.html', {
                                'form': form,
                                'post': self.object,
                                'error': 'Incorrect password.'
                            })

                    return render(request, 'core/password_form.html', {
                        'form': form,
                        'post': self.object,
                        'error': 'Invalid form submission.'
                    })

                # GET (or other POST like comment) -> show password form
                form = PasswordForm()
                return render(request, 'core/password_form.html', {
                    'form': form,
                    'post': self.object
                })

        response = super().dispatch(request, *args, **kwargs)
        if request.method == 'GET' and response.status_code == 200:
            _track_post_view(request, self.object)
        return response

    def get_object(self, queryset=None):
        # Unpublished posts must not be reachable (404, not indexable content).
        post = Post.objects.filter(slug=self.kwargs['slug'], is_published=True).first()
        if not post:
            old_url = PostSlugRedirect.objects.select_related('post').filter(
                old_slug=self.kwargs['slug'], post__is_published=True
            ).first()
            if old_url:
                return redirect(old_url.post.get_absolute_url(), permanent=True)
            raise Http404

        # A post without a category has no valid {category}/{slug} URL shape.
        if not post.category:
            raise Http404('This post has no category assigned.')

        if 'category' in self.kwargs and post.category.slug != self.kwargs['category']:
            # Wrong (or stale) category slug: 301 to the canonical URL.
            return redirect(
                'post_detail',
                category=post.category.slug,
                slug=post.slug,
                permanent=True
            )
        return post

    def _comment_form(self):
        return getattr(self, 'comment_form', None) or CommentForm(user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        post = self.object

        canonical_url = absolute_url(post.canonical_url or post.get_absolute_url())
        image_url = (
            absolute_url(post.social_image) if post.social_image else (
                absolute_url(post.thumbnail.url) if post.thumbnail else default_social_image()
            )
        )
        breadcrumbs = [('Home', '/')]
        if post.category:
            breadcrumbs.append((post.category.name, post.category.get_absolute_url()))
        breadcrumbs.append((post.title, None))

        context['post_absolute_url'] = canonical_url
        context['canonical_url'] = canonical_url
        context['thumbnail_absolute_url'] = image_url
        context['og_type'] = 'article'
        context['meta_description'] = post_meta_description(post)
        is_noindex = (
            getattr(settings, 'SEO_NOINDEX', False)
            or post.noindex
            or post.is_password_protected
        )
        context['seo_robots'] = (
            'noindex' if is_noindex else 'index'
        ) + (', nofollow' if getattr(settings, 'SEO_NOINDEX', False) or post.nofollow else ', follow')
        context['seo_page_title'] = format_title(post.seo_title or post.title)
        context['breadcrumbs'] = breadcrumbs
        context['post_json_ld'] = json_ld_text(build_article_json_ld(post, canonical_url, image_url))
        context['breadcrumb_json_ld'] = json_ld_text(build_breadcrumb_json_ld(breadcrumbs))

        # Downloads (fetched once, reused by the template)
        qualities = list(post.qualities.all()) if post.enable_downloads else []
        subtitles = list(post.subtitles.all()) if post.enable_downloads else []
        related_posts = (
            Post.objects.filter(category=post.category, is_published=True)
            .exclude(id=post.id)
            .select_related('category')[:4]
            if post.category else []
        )

        # Paginate top-level comments; each page includes the full approved
        # reply tree for those comments.
        comments_queryset = visible_comments(post).filter(parent__isnull=True)
        paginator = Paginator(comments_queryset, comments_per_page())
        comments_page = paginator.get_page(self.request.GET.get('comments_page') or 1)
        replies = (
            visible_comments(post)
            .filter(parent__isnull=False)
            .select_related('parent', 'parent__user')
        )
        thread_comments = build_comment_threads(comments_page.object_list, replies)
        comments_count = visible_comments(post).count()
        rating_summary = post.ratings.aggregate(
            average=Avg('score'),
            count=Count('pk'),
        )
        if self.request.user.is_authenticated:
            user_rating = post.ratings.filter(user=self.request.user).values_list(
                'score', flat=True
            ).first()
        else:
            token = _rating_cookie_token(self.request)
            voter_key = (
                f'anonymous:{hashlib.sha256(token.encode("ascii")).hexdigest()}'
                if token else ''
            )
            user_rating = (
                post.ratings.filter(voter_key=voter_key).values_list('score', flat=True).first()
                if voter_key else None
            )

        context.update({
            'related_posts': related_posts,
            'has_downloads': post.enable_downloads,
            'download_section_title': post.download_section_title,
            'qualities': qualities,
            'subtitles': subtitles,
            'show_download_section': bool(qualities or subtitles),
            'current_category': post.category,
            'comments': thread_comments,
            'comments_page_obj': comments_page,
            'comments_count': comments_count,
            'reply_form_token': make_form_token(),
            'average_rating': rating_summary['average'],
            'rating_count': rating_summary['count'],
            'user_rating': user_rating,
            'comment_form': self._comment_form(),
            'turnstile': turnstile_widget(),
            'can_moderate_comments': self.request.user.has_perm('core.change_comment'),
        })
        return context

    def post(self, request, *args, **kwargs):
        """
        Handle comment submissions.

        Neither reading nor posting requires an account. Protected posts are
        gated by dispatch() before this runs. All anti-spam checks run here
        (server side), so posting straight to the endpoint cannot bypass them.
        """
        self.object = self.get_object()
        if isinstance(self.object, HttpResponseBase):
            return self.object

        user = request.user if getattr(request, 'user', None) and request.user.is_authenticated else None
        rate_key = f'u{user.pk}' if user else f'ip_{get_client_ip(request)}'
        limit = check_rate_limit('comment', rate_key, request)
        if not limit.allowed:
            return rate_limited_response(request, limit, 'comment')

        form = CommentForm(request.POST, user=request.user)

        token_ok, token_reason = validate_form_token(request.POST.get('form_token'))
        if not token_ok:
            record_issue('comment_rejected', token_reason)
            form.add_error(
                None,
                'Your comment could not be submitted. Please reload the page and try again.',
            )

        human_ok, human_reason = verify_turnstile(request)
        if not human_ok:
            record_issue('comment_rejected', f'turnstile_{human_reason}')
            form.add_error(None, 'Human verification failed. Please try again.')

        if form.is_valid():
            text = form.cleaned_data['comment']
            name = form.cleaned_data.get('name') or ''
            email = form.cleaned_data.get('email') or ''

            if looks_like_link_spam(text):
                record_issue('comment_spam', 'too_many_links')
                form.add_error(
                    None,
                    'Your comment contains too many links and was not submitted.',
                )
                self.comment_form = form
                return self.render_to_response(self.get_context_data())

            allowed, reason = can_post_comment(user, self.object, text, ip=get_client_ip(request))
            if allowed:
                create_comment(user, self.object, text, name=name, email=email)
                messages.success(
                    request,
                    'Thanks! Your comment was submitted and will appear once a moderator approves it.'
                )
                return redirect(f'{self.object.get_absolute_url()}#comments')
            record_issue('comment_rejected', 'rate_limited')
            form.add_error(None, reason)

        self.comment_form = form
        return self.render_to_response(self.get_context_data())


@require_POST
def reply_to_comment(request, category, slug, parent_id):
    """Create a moderated reply, returning JSON for the inline reply form."""
    post = get_object_or_404(
        Post.objects.select_related('category'),
        slug=slug,
        category__slug=category,
        is_published=True,
    )
    if (
        post.is_password_protected
        and not request.session.get(f'post_{post.pk}_access')
    ):
        return redirect(post.get_absolute_url())

    parent = get_object_or_404(
        Comment,
        pk=parent_id,
        post=post,
        is_approved=True,
    )
    wants_json = 'application/json' in request.headers.get('Accept', '')
    redirect_url = f'{post.get_absolute_url()}#comment-{parent.pk}'

    def reject(message, status=400):
        if wants_json:
            return JsonResponse({'success': False, 'message': message}, status=status)
        messages.error(request, message)
        return redirect(redirect_url)

    user = request.user if request.user.is_authenticated else None
    if not (user and user.is_staff):
        rate_key = f'u{user.pk}' if user else f'ip_{get_client_ip(request)}'
        limit = check_rate_limit('comment', rate_key, request)
        if not limit.allowed:
            return reject(
                'You are commenting too quickly. Please try again later.',
                status=429,
            )

    form = CommentForm(request.POST, user=request.user)
    token_ok, token_reason = validate_form_token(request.POST.get('form_token'))
    if not token_ok:
        record_issue('comment_rejected', token_reason)
        return reject('Your reply could not be submitted. Please reload and try again.')

    human_ok, human_reason = verify_turnstile(request)
    if not human_ok:
        record_issue('comment_rejected', f'turnstile_{human_reason}')
        return reject('Human verification failed. Please try again.')

    if not form.is_valid():
        return reject(next(iter(form.errors.values()))[0])

    text = form.cleaned_data['comment']
    if looks_like_link_spam(text):
        record_issue('comment_spam', 'too_many_links')
        return reject('Your reply contains too many links and was not submitted.')

    allowed, reason = can_post_comment(
        user, post, text, ip=get_client_ip(request)
    )
    if not allowed:
        record_issue('comment_rejected', 'rate_limited')
        return reject(reason, status=429)

    reply = create_comment(
        user,
        post,
        text,
        name=form.cleaned_data.get('name') or '',
        email=form.cleaned_data.get('email') or '',
        parent=parent,
        is_approved=bool(user and user.is_staff),
    )
    message = (
        'Your reply has been posted.'
        if reply.is_approved
        else 'Thanks! Your reply will appear once a moderator approves it.'
    )
    if not wants_json:
        messages.success(request, message)
        return redirect(redirect_url)

    result = {
        'success': True,
        'approved': reply.is_approved,
        'message': message,
    }
    result['comment'] = {
        'id': reply.pk,
        'parent_id': parent.pk,
        'name': reply.display_name,
        'text': reply.comment,
        'created_at': date_format(reply.created_at, 'F j, Y \\a\\t g:i A'),
        'avatar_initial': reply.avatar_initial,
        'is_admin': reply.is_admin,
        'is_premium': reply.is_premium,
        'approved': reply.is_approved,
        'reply_url': reverse(
            'reply_to_comment',
            kwargs={
                'category': post.category.slug,
                'slug': post.slug,
                'parent_id': reply.pk,
            },
        ),
    }
    return JsonResponse(result, status=201)


@require_POST
def rate_post(request, category, slug):
    post = get_object_or_404(
        Post.objects.select_related('category'),
        slug=slug,
        category__slug=category,
        is_published=True,
    )
    if (
        post.is_password_protected
        and not request.session.get(f'post_{post.pk}_access')
    ):
        return redirect(post.get_absolute_url())

    raw_score = request.POST.get('rating', '')
    if not raw_score.isascii() or not raw_score.isdigit():
        messages.error(request, 'Choose a rating from 1 to 5 stars.')
        return redirect(f'{post.get_absolute_url()}#post-rating')
    score = int(raw_score)
    if not 1 <= score <= 5:
        messages.error(request, 'Choose a rating from 1 to 5 stars.')
        return redirect(f'{post.get_absolute_url()}#post-rating')

    user = request.user if request.user.is_authenticated else None
    token = ''
    if user:
        voter_key = f'user:{user.pk}'
    else:
        token = _rating_cookie_token(request)
        set_rating_cookie = not token
        token = token or secrets.token_urlsafe(32)
        voter_key = f'anonymous:{hashlib.sha256(token.encode("ascii")).hexdigest()}'

    try:
        with transaction.atomic():
            PostRating.objects.create(
                post=post,
                user=user,
                score=score,
                voter_key=voter_key,
            )
    except IntegrityError:
        messages.info(request, 'You have already rated this post. Your original rating is unchanged.')
    else:
        messages.success(request, 'Thanks for rating this post!')

    response = redirect(f'{post.get_absolute_url()}#post-rating')
    if token and not user and set_rating_cookie:
        response.set_cookie(
            POST_RATING_COOKIE_NAME,
            token,
            max_age=getattr(settings, 'POST_RATING_COOKIE_AGE', 60 * 60 * 24 * 365),
            httponly=True,
            secure=request.is_secure(),
            samesite='Lax',
        )
    return response



def search(request):  # Renamed to 'search' to match your original function name
    # Bound the query: very long queries make the icontains scan needlessly
    # expensive and are never legitimate.
    query = (request.GET.get('q') or '').strip()[:100]

    results = []
    page_obj = None
    is_paginated = False

    if query:
        limit = check_rate_limit('search', _client_key(request), request)
        if not limit.allowed:
            return rate_limited_response(request, limit, 'search')
        if len(query) < 2:
            query = ''

    if query:
        # Search in title, content, and excerpt fields
        results = Post.objects.filter(
            Q(title__icontains=query) | 
            Q(content__icontains=query) | 
            Q(excerpt__icontains=query), # Added excerpt field
            is_published=True  # CHANGED THIS LINE: Used 'is_published' instead of 'status'
        ).order_by('-published_date')  # Order by newest first
        
        # Pagination
        paginator = Paginator(results, 12)  # Show 12 posts per page
        page_number = request.GET.get('page')
        
        try:
            page_obj = paginator.get_page(page_number)
            results = page_obj.object_list
            is_paginated = paginator.num_pages > 1
        except PageNotAnInteger:
            page_obj = paginator.get_page(1)
            results = page_obj.object_list
        except EmptyPage:
            page_obj = paginator.get_page(paginator.num_pages)
            results = page_obj.object_list
    
    context = {
        'query': query,
        'results': results,
        'page_obj': page_obj,
        'is_paginated': is_paginated,
    }
    
    return render(request, 'core/search.html', context) # Kept your original template name 'core/search.html'


@staff_member_required
def seo_duplicate_check(request):
    title = (request.GET.get('seo_title') or '').strip()
    description = (request.GET.get('seo_description') or '').strip()
    post_id = request.GET.get('post_id')
    queryset = Post.objects.filter(is_published=True)
    if post_id and post_id.isdigit():
        queryset = queryset.exclude(pk=int(post_id))
    duplicate_title = bool(title) and queryset.filter(
        Q(seo_title__iexact=title) | (
            Q(seo_title__in=['', None]) & Q(title__iexact=title)
        )
    ).exists()
    duplicate_description = bool(description) and queryset.filter(
        seo_description__iexact=description
    ).exists()
    return JsonResponse({
        'duplicate_title': duplicate_title,
        'duplicate_description': duplicate_description,
    }) # Kept your original template name 'core/search.html'
@never_cache
def download_quality(request, pk):
    # Download links are the most scraped resource on the site.
    limit = check_rate_limit('download', _client_key(request), request)
    if not limit.allowed:
        return rate_limited_response(request, limit, 'download')

    quality = get_object_or_404(DownloadQuality, pk=pk)
    from subscriptions.utils import (
        user_has_active_subscription,
        generate_cdn_vip_token,
        append_vip_token_to_url
    )

    is_vip = user_has_active_subscription(request.user)

    if quality.is_premium and not is_vip:
        messages.warning(
            request,
            "🔒 This is a VIP high-speed download link. Please activate a VIP subscription to access it!"
        )
        return redirect('subscriptions:plan_list')

    # ------------------------------------------------------------------
    # Optional External Link Generator handoff (WordPress).
    #
    # Returns None unless the feature is enabled *and* fully configured, so a
    # disabled integration leaves this view exactly as it was. The actual
    # download destination is not revealed here: the visitor is redirected to
    # the WordPress generator with an opaque single-use token, and the URL is
    # only released by the redemption endpoint.
    # ------------------------------------------------------------------
    from .external_link_service import start_handoff

    handoff_response = start_handoff(request, quality, is_vip=is_vip)
    if handoff_response is not None:
        return handoff_response

    # Atomic counter update: no read-modify-write race, no full row rewrite.
    DownloadQuality.objects.filter(pk=quality.pk).update(
        download_count=F('download_count') + 1
    )

    download_url = quality.download_url
    # If user is authenticated and has active VIP status, generate signed token for CDN ad-free access
    if request.user.is_authenticated and is_vip:
        token = generate_cdn_vip_token(request.user.pk)
        download_url = append_vip_token_to_url(download_url, token)

    response = HttpResponseRedirect(download_url)
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    return response

@never_cache
def download_subtitle(request, pk):
    limit = check_rate_limit('download', _client_key(request), request)
    if not limit.allowed:
        return rate_limited_response(request, limit, 'download')

    subtitle = get_object_or_404(Subtitle, pk=pk)
    from subscriptions.utils import (
        user_has_active_subscription,
        generate_cdn_vip_token,
        append_vip_token_to_url
    )

    Subtitle.objects.filter(pk=subtitle.pk).update(
        download_count=F('download_count') + 1
    )

    download_url = subtitle.download_url
    if request.user.is_authenticated and user_has_active_subscription(request.user):
        token = generate_cdn_vip_token(request.user.pk)
        download_url = append_vip_token_to_url(download_url, token)

    response = HttpResponseRedirect(download_url)
    response['Cache-Control'] = 'no-cache, no-store, must-revalidate, max-age=0, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    return response

    
    
class TagDetailView(ListView):
    model = Post
    template_name = 'core/tag_detail.html'
    context_object_name = 'posts'
    paginate_by = 12

    def get_queryset(self):
        tag_slug = self.kwargs['slug']
        return Post.objects.filter(
            tags__slug=tag_slug,
            is_published=True
        ).order_by('-published_date')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
       
        context['tag'] = get_object_or_404(Tag, slug=self.kwargs['slug'])
        context['seo_robots'] = (
            'noindex, follow'
            if (
                getattr(settings, 'SEO_NOINDEX', False)
                or context['page_obj'].paginator.count < settings.SEO_MIN_ARCHIVE_POSTS
            )
            else 'index, follow'
        )
        return context
    
def robots_txt(request):
    return render(request, 'robots.txt', content_type='text/plain')

def PageView(request, slug):
    page = Page.objects.filter(slug=slug, is_published=True).first()
    if page is None:
        redirect_row = PageSlugRedirect.objects.select_related('page').filter(
            old_slug=slug, page__is_published=True
        ).first()
        if redirect_row:
            return redirect(redirect_row.page.get_absolute_url(), permanent=True)
        raise Http404
    canonical = absolute_url(page.canonical_url or page.get_absolute_url())
    breadcrumbs = [('Home', '/'), (page.title, None)]
    description = post_meta_description(page)
    page_json_ld = {
        '@context': 'https://schema.org',
        '@type': 'WebPage',
        '@id': canonical,
        'url': canonical,
        'name': page.seo_title or page.title,
        'description': description,
        'datePublished': page.published_date.isoformat() if page.published_date else None,
        'dateModified': page.updated_at.isoformat() if page.updated_at else None,
    }
    context = {
        'page': page,
        'canonical_url': canonical,
        'meta_description': description,
        'seo_robots': (
            'noindex, nofollow' if getattr(settings, 'SEO_NOINDEX', False) or page.noindex
            else ('index, nofollow' if page.nofollow else 'index, follow')
        ),
        'seo_page_title': format_title(page.seo_title or page.title),
        'page_json_ld': json_ld_text(page_json_ld),
        'breadcrumb_json_ld': json_ld_text(build_breadcrumb_json_ld(breadcrumbs)),
    }
    return render(request, 'core/page.html', context)   

class MediaListView(ListView):
    model = Media
    template_name = 'media/media_list.html' # Path to your template
    context_object_name = 'medias' # The name of the variable that will contain the list of media objects in your template
    ordering = ['-uploaded_at'] # Order by most recent upload

class MediaDetailView(DetailView):
    model = Media
    template_name = 'media/media_detail.html' # Path to your template
    context_object_name = 'media_item' # The name of the variable that will contain the single media object


def is_superuser(user):
    return user.is_superuser

@user_passes_test(is_superuser)
def import_subscribers_view(request):
    if request.method == 'POST':
        if 'csv_file' not in request.FILES:
            messages.error(request, 'No file was uploaded.')
            return redirect('import_subscribers')

        csv_file = TextIOWrapper(request.FILES['csv_file'].file, encoding='utf-8')
        reader = csv.reader(csv_file)
        imported_count = 0
        skipped_count = 0

        for row in reader:
            if len(row) > 0:
                email = row[0].strip()
                if email:
                    try:
                        Subscriber.objects.get_or_create(email=email)
                        imported_count += 1
                    except Exception as e:
                        messages.error(request, f'Could not import {email}: {e}')
                        skipped_count += 1
        
        messages.success(request, f'Successfully imported {imported_count} subscribers. Skipped {skipped_count} invalid emails.')
        return redirect('import_subscribers')

    return render(request, 'core/import_subscribers.html')