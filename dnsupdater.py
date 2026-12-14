import ipaddress
import json
import logging
import os.path
import socket
import urllib.request
from os import path
from urllib.parse import urlparse

import requests

LOG_FILE = '/root/dns-updates.log'

currentIp = None
storedIpFile = '/root/stored-ip'


def configure_logging():
    logging.basicConfig(
        filename=LOG_FILE,
        format='%(asctime)s %(levelname)-8s %(message)s',
        level=logging.INFO,
        datefmt='%Y-%m-%d %H:%M:%S',
    )


def _is_public_ip(ip):
    if (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None and not _is_public_ip(ip.ipv4_mapped):
            return False
        if ip.sixtofour is not None and not _is_public_ip(ip.sixtofour):
            return False
        if ip.teredo is not None and (
            not _is_public_ip(ip.teredo[0]) or not _is_public_ip(ip.teredo[1])
        ):
            return False
    return True


def external_ip_changed():
    global currentIp
    currentIp = urllib.request.urlopen('https://ident.me', timeout=10).read().decode('utf8')
    print(currentIp)

    if not path.exists(storedIpFile):
        logging.debug("IP file [{}] does not exist".format(storedIpFile))
        return True

    print("IP file exists")
    with open(storedIpFile, "r") as ip_file:
        storedIp = ip_file.read()

    # Check if stored IP matches current external IP
    if storedIp == currentIp:
        print("IP Address unchanged")
        return False
    return True


def save_stored_ip(ip):
    with open(storedIpFile, "w") as ip_file:
        ip_file.write(ip)


def validate_endpoint_url(url, resolver=None):
    """Ensure the DNS update endpoint is a public HTTPS URL without embedded credentials."""
    if not isinstance(url, str) or not url:
        raise ValueError("DNS endpoint URL must be a non-empty string.")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        raise ValueError("DNS endpoint URL must not contain whitespace or control characters.")

    parsed = urlparse(url)
    if parsed.scheme != 'https' or not parsed.hostname:
        raise ValueError("DNS endpoint URL must use https and include a hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("DNS endpoint URL must not include embedded credentials.")
    if '%' in parsed.hostname:
        raise ValueError("DNS endpoint host must not contain percent-encoded zones.")
    port = parsed.port

    hostname = parsed.hostname.rstrip('.').lower()
    if hostname in ('localhost', 'instance-data') or hostname.endswith(
        ('.localhost', '.local', '.internal')
    ):
        raise ValueError(f"Refusing local or internal DNS endpoint host: {parsed.hostname}")

    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None

    if ip is not None:
        if not _is_public_ip(ip):
            raise ValueError(f"Refusing non-public IP for DNS endpoint: {parsed.hostname}")
        return parsed.geturl()

    try:
        socket.inet_aton(hostname)
    except OSError:
        pass
    else:
        raise ValueError(f"Refusing ambiguous numeric IPv4 host: {parsed.hostname}")

    if resolver is None:
        resolver = socket.getaddrinfo
    try:
        infos = resolver(hostname, port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Could not resolve DNS endpoint host: {parsed.hostname}") from exc
    if not infos:
        raise ValueError(f"DNS endpoint host resolved to no addresses: {parsed.hostname}")

    for info in infos:
        addr = info[4][0].split('%', 1)[0]
        resolved_ip = ipaddress.ip_address(addr)
        if not _is_public_ip(resolved_ip):
            raise ValueError(f"DNS endpoint host resolves to non-public IP: {addr}")

    return parsed.geturl()


def updateDns():
    print("DNS Update requested for: " + currentIp)
    with open('creds.json') as creds_file:
        data = json.load(creds_file)
        url = validate_endpoint_url(data['url'])
        apikey = data['api-key']

        print("URL: " + url)

        # Issue GET request
        r = requests.get(url, headers={"x-api-key": apikey}, timeout=10, allow_redirects=False)
        r.raise_for_status()
        if getattr(r, 'is_redirect', False) or not (200 <= r.status_code < 300):
            raise RuntimeError(f"Unexpected DNS update response status: {r.status_code}")
        logging.debug(r)

        logging.info("DNS updated to " + currentIp)


def main():
    configure_logging()
    if external_ip_changed():
        updateDns()
        save_stored_ip(currentIp)
    else:
        logging.debug("IP unchanged")


if __name__ == "__main__":
    main()
