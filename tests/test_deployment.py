import importlib.util
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'deploy' / 'configure_nginx.py'


class NginxUpdateTests(unittest.TestCase):
    def load(self):
        self.assertTrue(SOURCE.exists(), 'missing safe nginx configuration updater')
        spec = importlib.util.spec_from_file_location('nginx_update', SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.configure

    def test_only_matching_https_server_gets_proxy_include(self):
        configure = self.load()
        old = '''# comment { }
server { listen 80; server_name star.wmmath.xin; location / { return 301 https://star.wmmath.xin$request_uri; } }
server { listen 443 ssl; server_name notes.wmmath.xin; location / { proxy_pass http://127.0.0.1:8080; } }
server { listen 443 ssl; server_name star.wmmath.xin; root /var/www/starfield; location / { try_files $uri $uri/ =404; } }
'''
        result = configure(old)
        self.assertIn('include /etc/nginx/snippets/starfield-api.conf;', result)
        self.assertEqual(result.splitlines()[:3], old.splitlines()[:3])
        self.assertEqual(configure(result), result)

    def test_quoted_braces_and_comments_do_not_break_scope(self):
        configure = self.load()
        old = 'server { listen [::]:443 ssl; server_name star.wmmath.xin; add_header X-Test "a{b}"; # }\n location / { try_files $uri =404; }}'
        self.assertEqual(configure(old).count('include /etc/nginx/snippets/starfield-api.conf;'), 1)

    def test_refuses_missing_ambiguous_or_preexisting_api_location(self):
        configure = self.load()
        for old in ['', 'server { listen 80; server_name star.wmmath.xin; }',
                    'server { listen 443 ssl; server_name star.wmmath.xin notes.wmmath.xin; }',
                    'server { listen 443 ssl; server_name star.wmmath.xin; location /api/ {} }',
                    'server { listen 443 ssl; server_name star.wmmath.xin; }' * 2]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                configure(old)


if __name__ == '__main__':
    unittest.main()
