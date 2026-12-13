from datetime import timedelta

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

import core.testing  # noqa: F401
from core.admin import PostAdmin, PostAdminForm
from core.models import Comment, Post, PostRating
from core.testing import make_comment, make_post, make_user


@override_settings(
    SECURE_SSL_REDIRECT=False,
    POST_VIEW_DEDUPE_SECONDS=120,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
class PostFeatureTests(TestCase):
    def setUp(self):
        cache.clear()
        self.post = make_post(title='Feature test post', slug='feature-test-post')
        self.url = self.post.get_absolute_url()
        self.rate_url = f'{self.url}rate/'

    def test_comment_call_to_action_targets_the_comment_section(self):
        response = self.client.get(self.url)
        html = response.content.decode()

        self.assertIn('href="#comments" class="post-comment-button"', html)
        self.assertContains(response, 'Leave a Comment')
        self.assertIn('id="comments"', html)

    def test_authenticated_rating_is_saved_and_shown(self):
        reader = make_user('rating-reader')
        self.client.force_login(reader)

        response = self.client.post(self.rate_url, {'rating': '4'})

        self.assertEqual(response.status_code, 302)
        rating = PostRating.objects.get(post=self.post)
        self.assertEqual(rating.user, reader)
        self.assertEqual(rating.score, 4)

        detail = self.client.get(self.url)
        self.assertEqual(detail.context['average_rating'], 4)
        self.assertEqual(detail.context['rating_count'], 1)
        self.assertEqual(detail.context['user_rating'], 4)
        self.assertContains(detail, 'You rated this post 4 out of 5 stars.')

    def test_rating_is_unique_per_post_and_authenticated_account(self):
        reader = make_user('single-rating-reader')
        self.client.force_login(reader)

        self.client.post(self.rate_url, {'rating': '2'})
        self.client.post(self.rate_url, {'rating': '5'})

        self.assertEqual(PostRating.objects.filter(post=self.post, user=reader).count(), 1)
        self.assertEqual(PostRating.objects.get(post=self.post, user=reader).score, 2)

    def test_guest_rating_uses_httponly_cookie_and_cannot_be_repeated(self):
        first_response = self.client.post(self.rate_url, {'rating': '5'})

        cookie = first_response.cookies['post_rating_voter']
        self.assertTrue(cookie['httponly'])
        self.assertEqual(PostRating.objects.filter(post=self.post).count(), 1)
        rating = PostRating.objects.get(post=self.post)
        self.assertIsNone(rating.user)
        self.assertTrue(rating.voter_key.startswith('anonymous:'))

        self.client.post(self.rate_url, {'rating': '1'})

        rating.refresh_from_db()
        self.assertEqual(PostRating.objects.filter(post=self.post).count(), 1)
        self.assertEqual(rating.score, 5)

        detail = self.client.get(self.url)
        self.assertEqual(detail.context['user_rating'], 5)

    def test_invalid_ratings_are_rejected_by_the_server(self):
        for value in ('0', '6', 'three', '3.5'):
            with self.subTest(value=value):
                response = self.client.post(self.rate_url, {'rating': value})
                self.assertEqual(response.status_code, 302)

        self.assertFalse(PostRating.objects.exists())

    def test_rating_average_and_count_are_aggregated_for_the_post(self):
        for username, score in (('rating-one', 3), ('rating-two', 5)):
            user = make_user(username)
            PostRating.objects.create(
                post=self.post,
                user=user,
                score=score,
                voter_key=f'user:{user.pk}',
            )

        response = self.client.get(self.url)

        self.assertEqual(response.context['average_rating'], 4)
        self.assertEqual(response.context['rating_count'], 2)
        self.assertContains(response, '4.0')
        self.assertContains(response, '2 ratings')

    def test_database_rejects_scores_outside_one_to_five(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PostRating.objects.create(
                    post=self.post,
                    score=6,
                    voter_key='anonymous:invalid-score',
                )

    def test_public_views_increment_once_per_visitor_within_the_window(self):
        self.client.get(self.url, HTTP_USER_AGENT='Mozilla/5.0', HTTP_ACCEPT='text/html')
        self.client.get(self.url, HTTP_USER_AGENT='Mozilla/5.0', HTTP_ACCEPT='text/html')

        self.post.refresh_from_db()
        self.assertEqual(self.post.views, 1)

    def test_public_view_counter_excludes_staff_and_obvious_bots(self):
        self.client.get(self.url, HTTP_USER_AGENT='Googlebot')
        staff = make_user('view-admin', is_staff=True)
        self.client.force_login(staff)
        self.client.get(self.url)

        self.post.refresh_from_db()
        self.assertEqual(self.post.views, 0)

    def test_post_admin_exposes_sortable_views_and_editable_publication_date(self):
        self.post.views = 27
        self.post.save(update_fields=['views'])
        staff = make_user('post-admin', is_staff=True, is_superuser=True)
        self.client.force_login(staff)

        changelist = self.client.get('/django-admin-backend-internal/core/post/')
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, 'Views')
        self.assertContains(changelist, '27')

        change_form = self.client.get(
            f'/django-admin-backend-internal/core/post/{self.post.pk}/change/'
        )
        self.assertEqual(change_form.status_code, 200)
        self.assertIn('published_date', change_form.context['adminform'].form.fields)
        self.assertContains(change_form, 'Views')
        self.assertIn('views', PostAdmin.readonly_fields)
        self.assertIn('views', PostAdmin.list_display)

        control_center_list = self.client.get('/control-center/core/post/')
        self.assertEqual(control_center_list.status_code, 200)
        self.assertContains(control_center_list, 'Views')
        self.assertContains(control_center_list, '27')

    def test_editing_publication_date_preserves_post_content_relations_and_stats(self):
        comment = make_comment(self.post, text='Keep this comment')
        reader = make_user('preserved-rating-reader')
        rating = PostRating.objects.create(
            post=self.post,
            user=reader,
            score=4,
            voter_key=f'user:{reader.pk}',
        )
        self.post.tags.add('preserved-tag')
        Post.objects.filter(pk=self.post.pk).update(views=19)
        original_content = self.post.content
        self.post.seo_title = 'Existing SEO title'
        self.post.seo_description = 'Existing SEO description'
        self.post.save(update_fields=['seo_title', 'seo_description'])

        published_date = timezone.now() - timedelta(days=14)
        form = PostAdminForm(
            data={
                'title': self.post.title,
                'slug': self.post.slug,
                'content': original_content,
                'excerpt': self.post.excerpt,
                'seo_title': self.post.seo_title,
                'seo_description': self.post.seo_description,
                'author': self.post.author_id,
                'category': self.post.category_id,
                'published_date': published_date.strftime('%Y-%m-%d %H:%M:%S'),
                'is_published': 'on',
                'tags': 'preserved-tag',
            },
            instance=self.post,
        )

        self.assertTrue(form.is_valid(), form.errors)
        updated_post = form.save()
        updated_post.refresh_from_db()

        self.assertEqual(updated_post.published_date.replace(microsecond=0), published_date.replace(microsecond=0))
        self.assertEqual(updated_post.content, original_content)
        self.assertEqual(updated_post.seo_title, 'Existing SEO title')
        self.assertEqual(updated_post.seo_description, 'Existing SEO description')
        self.assertEqual(updated_post.views, 19)
        self.assertEqual(list(updated_post.tags.names()), ['preserved-tag'])
        self.assertTrue(Comment.objects.filter(pk=comment.pk, post=updated_post).exists())
        self.assertTrue(PostRating.objects.filter(pk=rating.pk, post=updated_post).exists())

    def test_admin_rejects_future_publication_for_an_immediately_published_post(self):
        future_date = timezone.now() + timedelta(days=1)
        form = PostAdminForm(
            data={
                'title': self.post.title,
                'slug': self.post.slug,
                'content': self.post.content,
                'author': self.post.author_id,
                'category': self.post.category_id,
                'published_date': future_date.strftime('%Y-%m-%d %H:%M:%S'),
                'is_published': 'on',
                'tags': '',
            },
            instance=self.post,
        )

        self.assertFalse(form.is_valid())
        self.assertIn('published_date', form.errors)
