"""Content-Security-Policy header (phase 1) on dashboard responses."""
import unittest

from scripts.tests.dashboard_fixture import app as dashboard


class CspHeaderTests(unittest.TestCase):
    def test_csp_header_on_login_and_api(self):
        client = dashboard.app.test_client()
        for path in ('/login', '/api/status'):
            response = client.get(path)
            header = response.headers.get('Content-Security-Policy', '')
            self.assertIn("default-src 'self'", header, path)
            self.assertIn("script-src 'self' 'unsafe-inline'", header, path)
            self.assertIn("style-src 'self' 'unsafe-inline'", header, path)
            self.assertIn("object-src 'none'", header, path)
            self.assertIn("base-uri 'self'", header, path)
            self.assertIn("frame-ancestors 'none'", header, path)
            self.assertIn("form-action 'self'", header, path)
            self.assertEqual('DENY', response.headers.get('X-Frame-Options'))
            self.assertEqual('nosniff', response.headers.get('X-Content-Type-Options'))

    def test_csp_does_not_allow_wildcards(self):
        client = dashboard.app.test_client()
        header = client.get('/login').headers.get('Content-Security-Policy', '')
        self.assertNotIn('*', header)
        self.assertNotIn("'unsafe-eval'", header)


if __name__ == '__main__':
    unittest.main()
