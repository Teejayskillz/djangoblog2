from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

import core.testing  # noqa: F401
from core.models import Comment
from core.testing import make_comment, make_post, make_user


@override_settings(COMMENT_MIN_INTERVAL_SECONDS=0)
class CommentReplyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.token_patcher = mock.patch(
            'core.views.validate_form_token', return_value=(True, '')
        )
        self.token_patcher.start()
        self.addCleanup(self.token_patcher.stop)

        self.post = make_post()
        self.reader = make_user('reply-reader')
        self.parent_author = make_user('parent-author')
        self.parent = make_comment(
            self.post, self.parent_author, text='Original comment', approved=True
        )

    def reply_url(self, parent=None, post=None):
        return reverse(
            'reply_to_comment',
            kwargs={
                'category': (post or self.post).category.slug,
                'slug': (post or self.post).slug,
                'parent_id': (parent or self.parent).pk,
            },
        )

    def submit_reply(self, parent=None, text='A thoughtful reply.', **extra):
        return self.client.post(
            self.reply_url(parent),
            {'comment': text, 'form_token': 'valid-token', **extra},
            HTTP_ACCEPT='application/json',
        )

    def test_registered_user_reply_is_attached_and_moderated(self):
        self.client.force_login(self.reader)

        response = self.submit_reply(
            text='A registered user reply.',
            is_admin='1',
            is_approved='1',
            user=str(self.reader.pk),
            name='Administrator',
        )

        self.assertEqual(response.status_code, 201)
        reply = Comment.objects.get(comment='A registered user reply.')
        self.assertEqual(reply.parent, self.parent)
        self.assertEqual(reply.post, self.post)
        self.assertEqual(reply.user, self.reader)
        self.assertEqual(reply.name, self.reader.username)
        self.assertFalse(reply.is_approved)
        self.assertFalse(reply.is_admin)
        self.assertFalse(response.json()['approved'])
        self.assertEqual(response.json()['comment']['text'], reply.comment)
        self.assertNotContains(
            self.client.get(self.post.get_absolute_url()),
            'class="admin-badge"',
        )

    def test_staff_reply_is_approved_and_badged_from_authenticated_account(self):
        admin = make_user('site-admin', is_staff=True, is_superuser=True)
        self.client.force_login(admin)

        response = self.submit_reply(text='Official response', is_admin='false')

        self.assertEqual(response.status_code, 201)
        reply = Comment.objects.get(comment='Official response')
        self.assertEqual(reply.user, admin)
        self.assertTrue(reply.is_approved)
        self.assertTrue(reply.is_admin)
        self.assertTrue(response.json()['comment']['is_admin'])
        self.assertContains(self.client.get(self.post.get_absolute_url()), 'ADMIN')

    def test_staff_can_post_multiple_official_replies_without_public_throttle(self):
        admin = make_user('active-admin', is_staff=True, is_superuser=True)
        self.client.force_login(admin)

        responses = [
            self.submit_reply(text=f'Official response {index}.')
            for index in range(12)
        ]

        self.assertTrue(all(response.status_code == 201 for response in responses))
        self.assertEqual(Comment.objects.filter(user=admin, parent=self.parent).count(), 12)

    def test_anonymous_commenter_can_reply_with_their_supplied_display_name(self):
        response = self.submit_reply(
            text='A guest reply.',
            name='Guest Reply Author',
        )

        self.assertEqual(response.status_code, 201)
        reply = Comment.objects.get(comment='A guest reply.')
        self.assertIsNone(reply.user)
        self.assertEqual(reply.name, 'Guest Reply Author')
        self.assertEqual(reply.parent, self.parent)
        self.assertFalse(reply.is_admin)

    def test_reply_cannot_target_a_comment_from_another_post(self):
        other_post = make_post(slug='another-post')
        self.client.force_login(self.reader)

        wrong_parent_url = self.reply_url(parent=self.parent, post=other_post)
        response = self.client.post(
            wrong_parent_url,
            {'comment': 'Cross-post reply', 'form_token': 'valid-token'},
            HTTP_ACCEPT='application/json',
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Comment.objects.filter(comment='Cross-post reply').exists())

    def test_cannot_reply_to_a_comment_awaiting_moderation(self):
        pending = make_comment(
            self.post, self.reader, text='Not public yet', approved=False
        )
        self.client.force_login(self.reader)

        response = self.submit_reply(parent=pending, text='Reply to hidden comment')

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Comment.objects.filter(comment='Reply to hidden comment').exists())

    def test_empty_reply_is_rejected(self):
        self.client.force_login(self.reader)

        response = self.submit_reply(text='   ')

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Comment.objects.filter(parent=self.parent).exists())

    def test_duplicate_reply_is_rejected_server_side(self):
        self.client.force_login(self.reader)

        first = self.submit_reply(text='Do not post this twice.')
        duplicate = self.submit_reply(text='Do not post this twice.')

        self.assertEqual(first.status_code, 201)
        self.assertEqual(duplicate.status_code, 429)
        self.assertEqual(
            Comment.objects.filter(
                parent=self.parent,
                comment='Do not post this twice.',
            ).count(),
            1,
        )

    def test_multiple_and_nested_replies_render_under_their_actual_parents(self):
        admin = make_user('thread-admin', is_staff=True, is_superuser=True)
        self.client.force_login(admin)
        admin_response = self.submit_reply(parent=self.parent, text='Admin reply')
        admin_reply = Comment.objects.get(comment='Admin reply')

        self.client.force_login(self.reader)
        first_response = self.submit_reply(parent=self.parent, text='First reader reply')
        second_response = self.submit_reply(parent=self.parent, text='Second reader reply')
        nested_response = self.submit_reply(parent=admin_reply, text='Nested reader reply')

        self.assertEqual(admin_response.status_code, 201)
        self.assertEqual(first_response.status_code, 201)
        self.assertEqual(second_response.status_code, 201)
        self.assertEqual(nested_response.status_code, 201)
        first = Comment.objects.get(comment='First reader reply')
        second = Comment.objects.get(comment='Second reader reply')
        nested = Comment.objects.get(comment='Nested reader reply')
        self.assertEqual(first.parent, self.parent)
        self.assertEqual(second.parent, self.parent)
        self.assertEqual(nested.parent, admin_reply)

        Comment.objects.filter(pk__in=[first.pk, second.pk, nested.pk]).update(
            is_approved=True
        )
        html = self.client.get(self.post.get_absolute_url()).content.decode()
        self.assertLess(html.index('Original comment'), html.index('Admin reply'))
        self.assertLess(html.index('Admin reply'), html.index('Nested reader reply'))
        self.assertLess(html.index('Nested reader reply'), html.index('First reader reply'))
        self.assertIn('Replying to <strong>thread-admin</strong>', html)
        self.assertIn('Replying to <strong>parent-author</strong>', html)
        self.assertIn('5 comments', html)

    def test_inline_reply_textarea_uses_a_visible_label(self):
        response = self.client.get(self.post.get_absolute_url())

        self.assertContains(response, '<label class="reply-comment-label">Your reply')
        self.assertNotContains(response, '<label class="visually-hidden">Your reply')
