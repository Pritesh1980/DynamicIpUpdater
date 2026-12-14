import io
import json
import logging
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

# Prevent module-level logging.basicConfig(filename='/root/dns-updates.log') from opening /root on import.
logging.basicConfig(handlers=[logging.NullHandler()])

try:
    import requests  # noqa: F401
except ImportError:
    requests_stub = types.ModuleType('requests')
    requests_stub.get = MagicMock()
    sys.modules['requests'] = requests_stub

import dnsupdater


class ValidateEndpointUrlTests(unittest.TestCase):
    def test_accepts_valid_https_urls(self):
        api_gw = 'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update'
        custom = 'https://dns.example.com:8443/update?zone=home'
        self.assertEqual(dnsupdater.validate_endpoint_url(api_gw), api_gw)
        self.assertEqual(dnsupdater.validate_endpoint_url(custom), custom)

    def test_rejects_non_https_or_malformed_urls(self):
        bad_urls = [
            '',
            '   ',
            None,
            123,
            'http://example.com/update',
            'file:///etc/passwd',
            'https:///no-host',
            'https://user:pass@example.com/update',
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    dnsupdater.validate_endpoint_url(url)

    def test_rejects_local_internal_and_non_public_ip_hosts(self):
        bad_hosts = [
            'https://localhost/update',
            'https://LOCALHOST./update',
            'https://api.localhost/update',
            'https://printer.local/update',
            'https://metadata.internal/update',
            'https://127.0.0.1/update',
            'https://169.254.169.254/latest/meta-data/',
            'https://10.0.0.1/update',
            'https://192.168.1.1/update',
            'https://[::1]/update',
        ]
        for url in bad_hosts:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    dnsupdater.validate_endpoint_url(url)


class UpdateDnsTests(unittest.TestCase):
    def test_calls_requests_get_with_validated_url_timeout_and_no_redirects(self):
        creds = json.dumps({
            'url': 'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update',
            'api-key': 'secret-key',
        })
        response = MagicMock()
        with patch.object(dnsupdater, 'currentIp', '203.0.113.10'), \
             patch('builtins.open', return_value=io.StringIO(creds)), \
             patch.object(dnsupdater.requests, 'get', return_value=response) as mock_get:
            dnsupdater.updateDns()

        mock_get.assert_called_once_with(
            'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update',
            headers={'x-api-key': 'secret-key'},
            timeout=10,
            allow_redirects=False,
        )
        response.raise_for_status.assert_called_once_with()

    def test_rejects_invalid_url_without_issuing_request(self):
        creds = json.dumps({
            'url': 'http://169.254.169.254/latest/meta-data/',
            'api-key': 'secret-key',
        })
        with patch.object(dnsupdater, 'currentIp', '203.0.113.10'), \
             patch('builtins.open', return_value=io.StringIO(creds)), \
             patch.object(dnsupdater.requests, 'get') as mock_get:
            with self.assertRaises(ValueError):
                dnsupdater.updateDns()

        mock_get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
