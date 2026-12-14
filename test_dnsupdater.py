import io
import json
import os
import socket
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

try:
    import requests  # noqa: F401
except ImportError:
    requests_stub = types.ModuleType('requests')
    requests_stub.get = MagicMock()
    sys.modules['requests'] = requests_stub

import dnsupdater


def public_resolver(host, port, type=socket.SOCK_STREAM):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', port))]


class ValidateEndpointUrlTests(unittest.TestCase):
    def test_accepts_valid_https_urls(self):
        api_gw = 'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update'
        custom = 'https://dns.example.com:8443/update?zone=home'
        self.assertEqual(dnsupdater.validate_endpoint_url(api_gw, resolver=public_resolver), api_gw)
        self.assertEqual(dnsupdater.validate_endpoint_url(custom, resolver=public_resolver), custom)

    def test_rejects_non_https_malformed_control_chars_and_bad_ports(self):
        bad_urls = [
            '',
            '   ',
            None,
            123,
            'https://example.com/update\n',
            'https://exa\tmple.com/update',
            'http://example.com/update',
            'file:///etc/passwd',
            'https:///no-host',
            'https://user:pass@example.com/update',
            'https://example.com:99999/update',
            'https://example.com:abc/update',
            'https://[fe80::1%25eth0]/update',
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    dnsupdater.validate_endpoint_url(url, resolver=public_resolver)

    def test_rejects_local_internal_and_non_public_ip_hosts(self):
        bad_hosts = [
            'https://localhost/update',
            'https://LOCALHOST./update',
            'https://api.localhost/update',
            'https://instance-data/latest/meta-data/',
            'https://printer.local/update',
            'https://metadata.internal/update',
            'https://127.0.0.1/update',
            'https://127.1/update',
            'https://2130706433/update',
            'https://0x7f000001/update',
            'https://0/update',
            'https://169.254.169.254/latest/meta-data/',
            'https://10.0.0.1/update',
            'https://100.64.0.1/update',
            'https://192.168.1.1/update',
            'https://[::1]/update',
            'https://[::ffff:127.0.0.1]/update',
            'https://[2002:a9fe:a9fe::]/update',
        ]
        for url in bad_hosts:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    dnsupdater.validate_endpoint_url(url, resolver=public_resolver)

    def test_rejects_dns_names_resolving_to_non_public_addresses(self):
        def private_resolver(host, port, type=socket.SOCK_STREAM):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', port))]

        with self.assertRaises(ValueError):
            dnsupdater.validate_endpoint_url(
                'https://127.0.0.1.nip.io/update', resolver=private_resolver
            )

        def metadata_resolver(host, port, type=socket.SOCK_STREAM):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('169.254.169.254', port))]

        with self.assertRaises(ValueError):
            dnsupdater.validate_endpoint_url(
                'https://rebind.example.com/update', resolver=metadata_resolver
            )

    def test_rejects_resolution_failures(self):
        def failing_resolver(host, port, type=socket.SOCK_STREAM):
            raise socket.gaierror('lookup failed')

        with self.assertRaises(ValueError):
            dnsupdater.validate_endpoint_url(
                'https://missing.example.invalid/update', resolver=failing_resolver
            )


class UpdateDnsTests(unittest.TestCase):
    def test_calls_requests_get_with_validated_url_timeout_and_no_redirects(self):
        creds = json.dumps({
            'url': 'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update',
            'api-key': 'secret-key',
        })
        response = MagicMock(status_code=200, is_redirect=False)
        with patch.object(dnsupdater, 'currentIp', '203.0.113.10'), \
             patch.object(dnsupdater.socket, 'getaddrinfo', side_effect=public_resolver), \
             patch('builtins.open', return_value=io.StringIO(creds)), \
             patch.object(dnsupdater.requests, 'get', return_value=response) as mock_get, \
             patch.object(dnsupdater.logging, 'info') as mock_log_info:
            dnsupdater.updateDns()

        mock_get.assert_called_once_with(
            'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update',
            headers={'x-api-key': 'secret-key'},
            timeout=10,
            allow_redirects=False,
        )
        response.raise_for_status.assert_called_once_with()
        mock_log_info.assert_called_once_with('DNS updated to 203.0.113.10')

    def test_rejects_private_https_url_without_issuing_request(self):
        creds = json.dumps({
            'url': 'https://169.254.169.254/latest/meta-data/',
            'api-key': 'secret-key',
        })
        with patch.object(dnsupdater, 'currentIp', '203.0.113.10'), \
             patch('builtins.open', return_value=io.StringIO(creds)), \
             patch.object(dnsupdater.requests, 'get') as mock_get:
            with self.assertRaises(ValueError):
                dnsupdater.updateDns()

        mock_get.assert_not_called()

    def test_rejects_redirect_and_does_not_log_success(self):
        creds = json.dumps({
            'url': 'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update',
            'api-key': 'secret-key',
        })
        response = MagicMock(status_code=302, is_redirect=True)
        with patch.object(dnsupdater, 'currentIp', '203.0.113.10'), \
             patch.object(dnsupdater.socket, 'getaddrinfo', side_effect=public_resolver), \
             patch('builtins.open', return_value=io.StringIO(creds)), \
             patch.object(dnsupdater.requests, 'get', return_value=response), \
             patch.object(dnsupdater.logging, 'info') as mock_log_info:
            with self.assertRaises(RuntimeError):
                dnsupdater.updateDns()

        mock_log_info.assert_not_called()

    def test_propagates_http_error_and_does_not_log_success(self):
        creds = json.dumps({
            'url': 'https://abc123.execute-api.eu-west-1.amazonaws.com/prod/update',
            'api-key': 'secret-key',
        })
        response = MagicMock(status_code=500, is_redirect=False)
        response.raise_for_status.side_effect = RuntimeError('HTTP 500')
        with patch.object(dnsupdater, 'currentIp', '203.0.113.10'), \
             patch.object(dnsupdater.socket, 'getaddrinfo', side_effect=public_resolver), \
             patch('builtins.open', return_value=io.StringIO(creds)), \
             patch.object(dnsupdater.requests, 'get', return_value=response), \
             patch.object(dnsupdater.logging, 'info') as mock_log_info:
            with self.assertRaises(RuntimeError):
                dnsupdater.updateDns()

        mock_log_info.assert_not_called()


class MainRetryTests(unittest.TestCase):
    def test_writes_stored_ip_only_after_update_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ip_path = os.path.join(tmp, 'stored-ip')
            fake_urlopen = MagicMock()
            fake_urlopen.return_value.read.return_value = b'203.0.113.20'

            with patch.object(dnsupdater, 'storedIpFile', ip_path), \
                 patch.object(dnsupdater, 'configure_logging'), \
                 patch.object(dnsupdater.urllib.request, 'urlopen', fake_urlopen), \
                 patch.object(dnsupdater, 'updateDns', side_effect=RuntimeError('timeout')):
                with self.assertRaises(RuntimeError):
                    dnsupdater.main()
            self.assertFalse(os.path.exists(ip_path))

            with patch.object(dnsupdater, 'storedIpFile', ip_path), \
                 patch.object(dnsupdater, 'configure_logging'), \
                 patch.object(dnsupdater.urllib.request, 'urlopen', fake_urlopen), \
                 patch.object(dnsupdater, 'updateDns') as mock_update:
                dnsupdater.main()
            mock_update.assert_called_once_with()
            with open(ip_path, 'r') as f:
                self.assertEqual(f.read(), '203.0.113.20')


if __name__ == '__main__':
    unittest.main()
