"""
Comment service helpers.

Keeps the moderation rules, the public read queryset and the anti-spam checks
in one place so views, admin and tests agree on the behaviour.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import Comment

DEFAULT_MIN_INTERVAL = 20      # seconds between two comments by the same user
DEFAULT_MAX_PER_HOUR = 30      # comments per user per rolling hour
DEFAULT_DUPLICATE_WINDOW = 10  # minutes in which identical text is rejected


def comments_per_page():
    return int(getattr(settings, 'COMMENTS_PER_PAGE', 20))


def visible_comments(post):
    """
    Approved comments for one post, newest first.

    select_related keeps display_name and the premium badge (which reads the
    commenter's subscription) from issuing a query per comment.
    """
    return (
        Comment.objects.filter(post=post, is_approved=True)
        .select_related('user', 'user__subscription')
        .order_by('-created_at')
    )


def build_comment_threads(roots, replies):
    """Attach approved replies to their parents and annotate display depth."""
    roots = list(roots)
    comments_by_id = {comment.pk: comment for comment in roots}
    replies_by_parent = {}

    for reply in replies:
        comments_by_id[reply.pk] = reply
        replies_by_parent.setdefault(reply.parent_id, []).append(reply)

    for children in replies_by_parent.values():
        children.sort(key=lambda comment: (comment.created_at, comment.pk))

    pending = [(root, 0, None) for root in reversed(roots)]
    while pending:
        comment, depth, parent_name = pending.pop()
        comment.thread_depth = depth
        comment.reply_to_name = parent_name
        comment.thread_replies = replies_by_parent.get(comment.pk, [])
        for child in reversed(comment.thread_replies):
            parent = comments_by_id.get(child.parent_id)
            pending.append((child, depth + 1, parent.display_name if parent else ''))

    return roots


def can_post_comment(user, post, text, ip=None):
    """
    Lightweight, database-backed anti-spam checks.

    Returns (allowed, message). Staff are exempt so moderators are never
    throttled while answering comments.
    Supports both logged-in users and guest commenters.
    """
    if user and getattr(user, 'is_authenticated', False) and user.is_staff:
        return True, ''

    now = timezone.now()
    min_interval = int(getattr(settings, 'COMMENT_MIN_INTERVAL_SECONDS', DEFAULT_MIN_INTERVAL))
    max_per_hour = int(getattr(settings, 'COMMENT_MAX_PER_HOUR', DEFAULT_MAX_PER_HOUR))
    duplicate_window = int(
        getattr(settings, 'COMMENT_DUPLICATE_WINDOW_MINUTES', DEFAULT_DUPLICATE_WINDOW)
    )

    if user and getattr(user, 'is_authenticated', False):
        user_filter = {'user': user}
    else:
        user_filter = None

    if user_filter:
        recent = (
            Comment.objects.filter(**user_filter).order_by('-created_at').only('created_at').first()
        )
        if recent and min_interval > 0:
            elapsed = (now - recent.created_at).total_seconds()
            if elapsed < min_interval:
                wait = max(1, int(min_interval - elapsed))
                return False, f'You are commenting too quickly. Please wait {wait} more second(s).'

        if max_per_hour > 0:
            hour_ago = now - timedelta(hours=1)
            if Comment.objects.filter(**user_filter, created_at__gte=hour_ago).count() >= max_per_hour:
                return False, 'You have reached the comment limit for this hour. Please try again later.'

        if duplicate_window > 0:
            duplicate = Comment.objects.filter(
                **user_filter,
                post=post,
                comment=text,
                created_at__gte=now - timedelta(minutes=duplicate_window),
            ).exists()
            if duplicate:
                return False, 'You have already posted that comment.'
    else:
        # For guest comments: check for duplicate comment on the same post within duplicate window
        if duplicate_window > 0:
            duplicate = Comment.objects.filter(
                post=post,
                comment=text,
                created_at__gte=now - timedelta(minutes=duplicate_window),
            ).exists()
            if duplicate:
                return False, 'You have already posted that comment.'

    return True, ''


def create_comment(user, post, text, name='', email='', parent=None, is_approved=False):
    """
    Persist a comment for the logged-in user or guest.

    If logged in, author details come from the account.
    If guest, author details come from the provided name/email.
    Comments default to moderation; trusted callers may explicitly approve them.
    """
    if user and getattr(user, 'is_authenticated', False):
        comment_user = user
        comment_name = (user.get_full_name() or user.username)[:100]
        comment_email = (user.email or '')[:254]
    else:
        comment_user = None
        comment_name = (name.strip() if name and name.strip() else 'Guest')[:100]
        comment_email = (email.strip() if email else '')[:254]

    return Comment.objects.create(
        post=post,
        user=comment_user,
        name=comment_name,
        email=comment_email,
        comment=text,
        parent=parent,
        is_approved=is_approved,
    )
