import ipaddress
import logging
import urllib.request
import os.path
from os import path
from urllib.parse import urlparse
import json
import requests

# logging.basicConfig(filename='/root/dns-updates.log',level=logging.INFO)
logging.basicConfig(
    filename='/root/dns-updates.log',
    format='%(asctime)s %(levelname)-8s %(message)s',
    level=logging.INFO,
    datefmt='%Y-%m-%d %H:%M:%S')

currentIp = None
storedIpFile = '/root/stored-ip'


def external_ip_changed():
    global currentIp  
    currentIp = urllib.request.urlopen('https://ident.me').read().decode('utf8')
    print(currentIp)
   
    if( not path.exists(storedIpFile) ):
        logging.debug("IP file [{}] does not exist".format(storedIpFile))
        with open(storedIpFile, "w") as ip_file:
            ip_file.write(currentIp)
        return True
    else:
        print("IP file exists")
        with open(storedIpFile, "r") as ip_file:
            storedIp = ip_file.read()

        # Check if stored IP matches current external IP
        if( storedIp == currentIp ):
            print("IP Address unchanged")
            return False
        else:
            with open(storedIpFile, "w") as ip_file:
                ip_file.write(currentIp)
            return True



  

def validate_endpoint_url(url):
    """Ensure the DNS update endpoint is a public HTTPS URL without embedded credentials."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("DNS endpoint URL must be a non-empty string.")
    parsed = urlparse(url)
    if parsed.scheme != 'https' or not parsed.hostname:
        raise ValueError("DNS endpoint URL must use https and include a hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("DNS endpoint URL must not include embedded credentials.")
    hostname = parsed.hostname.rstrip('.').lower()
    if hostname == 'localhost' or hostname.endswith(('.localhost', '.local', '.internal')):
        raise ValueError(f"Refusing local or internal DNS endpoint host: {parsed.hostname}")
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None
    if ip is not None and (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        raise ValueError(f"Refusing non-public IP for DNS endpoint: {parsed.hostname}")
    return parsed.geturl()


def updateDns():
    print("DNS Update requested for: " + currentIp) 
    with open('creds.json') as creds_file:
        data = json.load(creds_file)
        # print(data)
        url = validate_endpoint_url(data['url'])
        apikey = data['api-key']

        print("URL: " + url)
        print("Api-Key: " + apikey)

        # Issue GET request
        r = requests.get(url, headers={"x-api-key": apikey}, timeout=10, allow_redirects=False)
        r.raise_for_status()
        logging.debug(r)

        logging.info("DNS updated to " + currentIp)


def main():
    if( external_ip_changed() ): 
        updateDns()
    else:
        logging.debug("IP unchanged")




if __name__=="__main__":
    main()
