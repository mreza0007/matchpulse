import socket
import unittest
from unittest.mock import patch, MagicMock
from news_http import PublicHTTPS


class PublicFeedConnectionTests(unittest.TestCase):
    @patch("news_http.ssl.create_default_context")
    @patch("news_http.socket.socket")
    @patch("news_http.socket.getaddrinfo")
    def test_ipv4_preferred_before_ipv6(self, dns, make_socket, tls):
        dns.return_value=[
            (socket.AF_INET6,socket.SOCK_STREAM,6,"",("2606:4700::1111",443,0,0)),
            (socket.AF_INET,socket.SOCK_STREAM,6,"",("1.1.1.1",443))
        ]
        fake=MagicMock()
        make_socket.return_value=fake
        tls.return_value.wrap_socket.return_value=fake
        connection=PublicHTTPS("example.org",timeout=3)
        connection.connect()
        fake.connect.assert_called_once_with(("1.1.1.1",443))

    @patch("news_http.socket.getaddrinfo")
    def test_private_dns_answer_rejected_without_connecting(self, dns):
        dns.return_value=[
            (socket.AF_INET,socket.SOCK_STREAM,6,"",("1.1.1.1",443)),
            (socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))
        ]
        with self.assertRaises(ValueError):
            PublicHTTPS("example.org",timeout=3).connect()

if __name__=="__main__":
    unittest.main()
