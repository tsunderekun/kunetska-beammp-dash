import socket
import socketserver
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from dashboard import proxy


def receive(sock, count):
    result = b''
    while len(result) < count:
        part = sock.recv(count - len(result))
        if not part:
            raise EOFError()
        result += part
    return result


class HTTPHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404 if self.path == '/missing' else 200)
        self.end_headers()
        self.wfile.write(b'local response')

    def log_message(self, *args):
        pass


class SocksHandler(socketserver.BaseRequestHandler):
    def handle(self):
        s, server = self.request, self.server
        try:
            greeting = receive(s, 3)
            if server.bad_reply:
                s.sendall(b'\x04\x00')
                return
            s.sendall(b'\x05' + greeting[2:3])
            if greeting[2] == 2:
                head = receive(s, 2)
                user = receive(s, head[1])
                password = receive(s, receive(s, 1)[0])
                if server.bad_auth or (user, password) != (b'user', b'pass'):
                    s.sendall(b'\x01\x01')
                    return
                s.sendall(b'\x01\x00')
            head = receive(s, 4)
            server.atyp = head[3]
            length = {1: 4, 4: 16}.get(head[3])
            if length is None:
                length = receive(s, 1)[0]
            server.address = receive(s, length)
            receive(s, 2)
            s.sendall(b'\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00')
            with socket.create_connection(('127.0.0.1', server.http_port), timeout=2) as upstream:
                request = b''
                while b'\r\n\r\n' not in request:
                    chunk = s.recv(4096)
                    if not chunk:
                        return
                    request += chunk
                upstream.sendall(request)
                while True:
                    part = upstream.recv(4096)
                    if not part:
                        break
                    s.sendall(part)
        except (OSError, EOFError):
            pass


class ProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), HTTPHandler)
        cls.socks = socketserver.ThreadingTCPServer(('127.0.0.1', 0), SocksHandler)
        cls.socks.http_port = cls.http.server_port
        cls.socks.bad_reply = cls.socks.bad_auth = False
        for server in (cls.http, cls.socks):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.http, cls.socks):
            server.shutdown()
            server.server_close()

    def tearDown(self):
        self.socks.bad_reply = self.socks.bad_auth = False

    def proxy_url(self, scheme='socks5h', credentials=''):
        return '%s://%s127.0.0.1:%d' % (scheme, credentials, self.socks.server_address[1])

    def test_parse(self):
        self.assertIsNone(proxy.parse_proxy(''))
        self.assertEqual(proxy.parse_proxy('socks5://u:p@[::1]:1080'),
                         dict(scheme='socks5', host='::1', port=1080, username='u', password='p'))
        for scheme in ('http', 'https', 'socks5', 'socks5h'):
            self.assertEqual(proxy.parse_proxy(scheme + '://host:123')['scheme'], scheme)
        for value in ('ftp://host:3', 'http://host', 'http://host:0',
                      'http://u@host:4', 'http://host:4/path', 'socks5://host:abc',
                      'http://host:4?x=1', 'http://host:99999'):
            with self.subTest(value=value), self.assertRaises(proxy.ProxyError):
                proxy.parse_proxy(value)

    def test_direct_and_http_error(self):
        status, _, body = proxy.request('http://127.0.0.1:%d/missing' % self.http.server_port)
        self.assertEqual((status, body), (404, b'local response'))

    def test_ipv4_connect_and_get(self):
        status, _, body = proxy.request('http://127.0.0.1:%d/' % self.http.server_port,
                                        proxy=self.proxy_url('socks5'))
        self.assertEqual((status, body, self.socks.atyp), (200, b'local response', 1))

    def test_domain_and_auth(self):
        status, _, _ = proxy.request('http://example.test:%d/' % self.http.server_port,
                                     proxy=self.proxy_url(credentials='user:pass@'))
        self.assertEqual((status, self.socks.atyp, self.socks.address), (200, 3, b'example.test'))

    def test_local_dns(self):
        with mock.patch.object(proxy.socket, 'getaddrinfo', wraps=socket.getaddrinfo) as lookup:
            proxy.request('http://localhost:%d/' % self.http.server_port, proxy=self.proxy_url('socks5'))
            self.assertTrue(any(call.args[0] == 'localhost' for call in lookup.call_args_list))
            self.assertIn(self.socks.atyp, (1, 4))

    def test_bad_auth(self):
        self.socks.bad_auth = True
        with self.assertRaises(proxy.ProxyError):
            proxy.request('http://example.test/', proxy=self.proxy_url(credentials='user:pass@'))

    def test_bad_reply(self):
        self.socks.bad_reply = True
        with self.assertRaises(proxy.ProxyError):
            proxy.request('http://example.test/', proxy=self.proxy_url())

    def test_connection_refused(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        with self.assertRaises(proxy.ProxyError):
            proxy.request('http://example.test/', proxy='socks5h://127.0.0.1:%d' % port, timeout=1)

    def test_tls_target_sni(self):
        with mock.patch.object(proxy.ssl, 'create_default_context') as context:
            context.return_value.wrap_socket.side_effect = ssl_error = OSError('TLS test')
            with self.assertRaises(proxy.ProxyError):
                proxy.request('https://example.test/', proxy=self.proxy_url())
            context.return_value.wrap_socket.assert_called_once()
            self.assertEqual(context.return_value.wrap_socket.call_args.kwargs['server_hostname'], 'example.test')
            self.assertIsInstance(ssl_error, OSError)


if __name__ == '__main__':
    unittest.main()
