"""HTTP requests through direct, HTTP(S), or SOCKS5 proxy connections."""
import http.client
import ipaddress
import socket
import ssl
import struct
import urllib.error
import urllib.parse
import urllib.request


class ProxyError(Exception):
    """A proxy, connection, or TLS operation failed."""


def parse_proxy(url):
    if url == '':
        return None
    if not isinstance(url, str) or any(c.isspace() for c in url):
        raise ProxyError('Invalid proxy URL')
    try:
        p = urllib.parse.urlsplit(url)
        if (p.scheme not in ('http', 'https', 'socks5', 'socks5h') or
                not p.hostname or p.port is None or not 1 <= p.port <= 65535 or
                p.path not in ('', '/') or p.query or p.fragment or
                (p.username is None) != (p.password is None)):
            raise ValueError()
        username = urllib.parse.unquote(p.username) if p.username is not None else None
        password = urllib.parse.unquote(p.password) if p.password is not None else None
        if username is not None and (not username or not password or
                len(username.encode()) > 255 or len(password.encode()) > 255):
            raise ValueError()
        return dict(scheme=p.scheme, host=p.hostname, port=p.port,
                    username=username, password=password)
    except (ValueError, UnicodeError):
        raise ProxyError('Invalid proxy URL') from None


def _read_exact(sock, count):
    result = b''
    while len(result) < count:
        chunk = sock.recv(count - len(result))
        if not chunk:
            raise ProxyError('Unexpected end of proxy response')
        result += chunk
    return result


def _socks_connect(sock, settings, host, port):
    auth = settings['username'] is not None
    sock.sendall(b'\x05\x01' + (b'\x02' if auth else b'\x00'))
    response = _read_exact(sock, 2)
    if response != (b'\x05\x02' if auth else b'\x05\x00'):
        raise ProxyError('SOCKS5 authentication method rejected')
    if auth:
        user, password = settings['username'].encode(), settings['password'].encode()
        sock.sendall(b'\x01' + bytes([len(user)]) + user + bytes([len(password)]) + password)
        if _read_exact(sock, 2) != b'\x01\x00':
            raise ProxyError('SOCKS5 authentication failed')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is None and settings['scheme'] == 'socks5':
        address = ipaddress.ip_address(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][4][0])
    if address is not None:
        encoded = bytes([1 if address.version == 4 else 4]) + address.packed
    else:
        name = host.encode('idna')
        if not 0 < len(name) <= 255:
            raise ProxyError('Invalid target hostname')
        encoded = b'\x03' + bytes([len(name)]) + name
    sock.sendall(b'\x05\x01\x00' + encoded + struct.pack('!H', port))
    version, status, reserved, atyp = _read_exact(sock, 4)
    if version != 5 or status != 0 or reserved != 0:
        raise ProxyError('SOCKS5 CONNECT failed')
    if atyp == 1:
        length = 4
    elif atyp == 4:
        length = 16
    elif atyp == 3:
        length = _read_exact(sock, 1)[0]
    else:
        raise ProxyError('Invalid SOCKS5 response address')
    _read_exact(sock, length + 2)


class _SocksHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, port, settings, timeout, secure=False):
        super().__init__(host, port, timeout=timeout)
        self.settings, self.secure = settings, secure

    def connect(self):
        sock = socket.create_connection((self.settings['host'], self.settings['port']), self.timeout)
        try:
            _socks_connect(sock, self.settings, self.host, self.port)
            if self.secure:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
            self.sock = sock
        except Exception:
            sock.close()
            raise


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Return redirect responses as-is instead of following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, method='GET', data=None, headers=None, timeout=10, proxy='', follow_redirects=True):
    settings = parse_proxy(proxy)
    try:
        target = urllib.parse.urlsplit(url)
        if target.scheme not in ('http', 'https') or not target.hostname or target.username is not None:
            raise ProxyError('Invalid target URL')
        port = target.port or (443 if target.scheme == 'https' else 80)
        if settings and settings['scheme'] in ('socks5', 'socks5h'):
            conn = _SocksHTTPConnection(target.hostname, port, settings, timeout, target.scheme == 'https')
            path = urllib.parse.urlunsplit(('', '', target.path or '/', target.query, ''))
            try:
                conn.request(method, path, body=data, headers=headers or {})
                response = conn.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            finally:
                conn.close()
        handler = urllib.request.ProxyHandler({'http': proxy, 'https': proxy} if settings else {})
        handlers = [handler]
        if not follow_redirects:
            handlers.append(_NoRedirectHandler())
        if settings and settings['username'] is not None:
            manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            manager.add_password(None, '%s://%s:%d' % (settings['scheme'], settings['host'], settings['port']),
                                 settings['username'], settings['password'])
            handlers.append(urllib.request.ProxyBasicAuthHandler(manager))
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        try:
            response = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, dict(response.headers.items()), response.read()
    except ProxyError:
        raise
    except (OSError, ValueError, UnicodeError, http.client.HTTPException) as exc:
        raise ProxyError('Proxy or connection failure (%s)' % type(exc).__name__) from None
