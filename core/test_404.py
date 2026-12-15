from django.test import TestCase, override_settings


@override_settings(DEBUG=False, ALLOWED_HOSTS=['testserver'])
class CustomNotFoundPageTests(TestCase):
    def assert_custom_404(self, path, follow=False):
        response = self.client.get(path, follow=follow)

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, '404.html')
        self.assertContains(
            response,
            "Oops! The page you're looking for could not be found.",
            status_code=404,
        )
        self.assertContains(response, 'name="robots" content="noindex, nofollow"', status_code=404)
        self.assertContains(response, 'name="q"', status_code=404)
        self.assertContains(response, 'Go Back Home', status_code=404)
        self.assertContains(response, 'Go Back', status_code=404)
        self.assertNotContains(response, 'rel="canonical"', status_code=404)
        self.assertNotContains(response, 'Traceback', status_code=404)
        return response

    def test_missing_public_page_uses_branded_404_and_search(self):
        response = self.assert_custom_404('/this-page-does-not-exist/')

        self.assertContains(response, 'action="/search/"', status_code=404)
        self.assertContains(response, 'href="/"', status_code=404)

    def test_invalid_post_and_category_urls_return_404(self):
        self.assert_custom_404('/movies/does-not-exist/')
        self.assert_custom_404('/category/does-not-exist/')

    def test_trailing_and_non_trailing_invalid_urls_end_at_404(self):
        self.assert_custom_404('/missing-public-page/')
        self.assert_custom_404('/missing-public-page')
        self.assert_custom_404('/not/a/real/public/route')

    def test_valid_non_trailing_route_keeps_append_slash_redirect(self):
        response = self.client.get('/search')

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], '/search/')
