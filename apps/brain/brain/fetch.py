"""Bounded fetches connected to the DNS address we checked, including TLS SNI."""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .security import BrainError

MAX_BYTES = 512 * 1024
NAT64_PREFIXES = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1
        if tag in {"p", "br", "div", "li", "h1", "h2"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def checked_url(url, resolver=socket.getaddrinfo):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or any(ord(c) < 33 for c in url)
            or len(url) > 4096
        ):
            raise ValueError()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port not in {80, 443}:
            raise ValueError()
        addresses = resolver(parsed.hostname, port, type=socket.SOCK_STREAM)
        if not addresses:
            raise ValueError()
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            mapped = (
                isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None
            )
            nat64 = isinstance(ip, ipaddress.IPv6Address) and any(
                ip in prefix for prefix in NAT64_PREFIXES
            )
            if (
                not ip.is_global
                or ip.is_multicast
                or ip.is_unspecified
                or mapped
                or nat64
            ):
                raise ValueError()
        return parsed, addresses[0]
    except (ValueError, OSError):
        raise BrainError("unsafe_url") from None


class PinnedConnection(http.client.HTTPConnection):
    def __init__(self, parsed, address):
        super().__init__(
            parsed.hostname,
            port=parsed.port or (443 if parsed.scheme == "https" else 80),
            timeout=12,
        )
        self.parsed, self.address = parsed, address

    def connect(self):
        family, socktype, proto, _, sockaddr = self.address
        sock = socket.socket(family, socktype, proto)
        sock.settimeout(self.timeout)
        try:
            sock.connect(sockaddr)
            if self.parsed.scheme == "https":
                sock = ssl.create_default_context().wrap_socket(
                    sock, server_hostname=self.host
                )
            self.sock = sock
        except BaseException:
            sock.close()
            raise


def expire_connection(conn, holder):
    """Interrupt reads even after HTTPConnection gives ownership to the response."""
    try:
        sock = conn.sock
        if sock is None and holder:
            sock = holder[0].fp.raw._sock
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    except (OSError, AttributeError):
        pass


def fetch(url: str, resolver=socket.getaddrinfo, connection=PinnedConnection) -> str:
    deadline = time.monotonic() + 40
    for _ in range(6):
        parsed, address = checked_url(url, resolver)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BrainError("fetch_timeout")
        conn = connection(parsed, address)
        holder = []
        timer = threading.Timer(remaining, expire_connection, (conn, holder))
        timer.start()
        try:
            conn.request(
                "GET",
                (parsed.path or "/") + ("?" + parsed.query if parsed.query else ""),
                headers={"User-Agent": "Lona-Brain/1", "Accept-Encoding": "identity"},
            )
            response = conn.getresponse()
            holder.append(response)
            if response.status in {301, 302, 303, 307, 308}:
                url = urljoin(url, response.getheader("Location", ""))
                continue
            if response.status != 200:
                raise BrainError(f"http_{response.status}")
            mime = response.getheader("Content-Type", "").split(";")[0].strip().lower()
            if (
                mime not in {"text/html", "text/plain"}
                or response.getheader("Content-Encoding", "identity") != "identity"
            ):
                raise BrainError("unsupported_content_type")
            raw = response.read(MAX_BYTES + 1)
            if time.monotonic() >= deadline:
                raise BrainError("fetch_timeout")
            if len(raw) > MAX_BYTES:
                raise BrainError("source_too_large")
            text = raw.decode("utf-8", errors="replace")
            if mime == "text/html":
                parser = TextParser()
                parser.feed(text)
                text = "".join(parser.parts)
            if re.search(
                r"subscribe to (?:continue|read)|sign in to (?:continue|read)|subscription required|paywall",
                text,
                re.IGNORECASE,
            ):
                raise BrainError("paywall")
            text = text.strip()
            if not text:
                raise BrainError("empty_source")
            return text[:100_000]
        except (OSError, http.client.HTTPException):
            raise BrainError("fetch_unavailable") from None
        finally:
            timer.cancel()
            timer.join()
            conn.close()
    raise BrainError("too_many_redirects")
