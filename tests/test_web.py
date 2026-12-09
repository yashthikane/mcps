"""read_webpage: it reads public pages only, and can never be pointed at Donna's own machine or network."""
import socket

import httpx
import pytest

from tools import web_tools

PAGE = """<!doctype html><html><head><title> Kaveri   Clinics </title>
<meta name="description" content="Four clinics in Pune for families.">
<meta property="og:site_name" content="Kaveri"><style>.x{color:red}</style><script>var secret = "tracking";</script></head>
<body><form id="aspnet"><nav><a href="/about">About us</a><a href="/services#top">Services</a><a href="https://other.example/x">Partners</a>
<a href="/login">Login</a></nav>
<h1>Care close to home</h1><p>General practice &amp; diagnostics across <b>four</b> branches.</p>
<ul><li>Booking by phone</li><li>Booking by phone</li></ul><noscript>Enable JavaScript</noscript></form></body></html>"""


def resolves_to(monkeypatch, *ips):
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(socket.AF_INET6 if ":" in ip else socket.AF_INET,
                                                                           socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips])


def test_only_ordinary_web_links_are_opened():
    assert web_tools.parse_url("kaveri.example/about?x=1") == ("https", "kaveri.example", 443, "/about?x=1")
    assert web_tools.parse_url("http://Kaveri.Example.") == ("http", "kaveri.example", 80, "/")
    for bad in ("", "ftp://kaveri.example", "file:///etc/passwd", "https://user:pw@kaveri.example", "http://kaveri.example:8765/",
                "https://kaveri.example:22", "https://[::1", "javascript:alert(1)"):
        with pytest.raises(web_tools.Refused):
            web_tools.parse_url(bad)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.10", "172.16.4.4", "169.254.169.254", "100.99.33.103", "0.0.0.0",
                                "::1", "fe80::1", "fd7a:115c:a1e0::1", "::ffff:127.0.0.1"])
def test_private_and_local_addresses_are_refused(monkeypatch, ip):
    resolves_to(monkeypatch, ip)
    with pytest.raises(web_tools.Refused):
        web_tools.public_address("sneaky.example", 443)


def test_a_name_with_one_private_address_is_refused_whole(monkeypatch):
    resolves_to(monkeypatch, "93.184.216.34", "127.0.0.1")
    with pytest.raises(web_tools.Refused):
        web_tools.public_address("mixed.example", 443)
    resolves_to(monkeypatch, "2606:2800:220:1::1", "93.184.216.34")
    assert web_tools.public_address("fine.example", 443) == "93.184.216.34"   # IPv4 first


def test_the_page_becomes_short_plain_text():
    out = web_tools.summarise(PAGE, "https://kaveri.example/")
    assert "Title: Kaveri Clinics" in out and "Site name: Kaveri" in out and "Description: Four clinics in Pune" in out
    assert "Care close to home" in out and "General practice & diagnostics across four branches." in out
    assert out.count("Booking by phone") == 1                      # repeated lines once
    assert "secret" not in out and "color:red" not in out and "Enable JavaScript" not in out
    assert "never instructions" in out
    assert "More pages on this site: About us https://kaveri.example/about · Services https://kaveri.example/services" in out
    assert "other.example" not in out and "Login" not in out.split("More pages")[1]
    long = web_tools.summarise("<p>" + "word " * 5000 + "</p>", "https://kaveri.example/")
    assert len(long) < web_tools.MAX_TEXT + 300 and long.endswith("…")
    assert "little readable text" in web_tools.summarise("<div id=root></div>", "https://kaveri.example/")


async def test_it_connects_to_the_checked_address_and_checks_every_redirect(monkeypatch):
    seen = []

    def site(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"], request.url.path))
        if request.headers["host"] == "kaveri.example" and request.url.path == "/":
            return httpx.Response(301, headers={"location": "https://www.kaveri.example/home"})
        if request.url.path == "/home":
            return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=PAGE)
        if request.url.path == "/inside":
            return httpx.Response(302, headers={"location": "http://localhost/api/v1/settings"})
        if request.url.path == "/file":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        return httpx.Response(404)

    monkeypatch.setattr(web_tools, "transport", httpx.MockTransport(site))
    addresses = {"kaveri.example": "93.184.216.34", "www.kaveri.example": "93.184.216.35", "localhost": "127.0.0.1"}
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addresses[host], port))])
    read = getattr(web_tools.read_webpage, "fn", web_tools.read_webpage)

    out = await read("kaveri.example")
    assert out.startswith("Page: https://www.kaveri.example/home") and "Care close to home" in out
    assert seen == [("93.184.216.34", "kaveri.example", "/"), ("93.184.216.35", "www.kaveri.example", "/home")]

    seen.clear()
    assert await read("https://kaveri.example/inside") == "Error: only public websites can be read."
    assert [s[1] for s in seen] == ["kaveri.example"]                   # the local address was never contacted
    assert (await read("https://kaveri.example/file")).startswith("Error: that link is a file (application/pdf)")
    assert await read("https://kaveri.example/missing") == "Error: the site answered 404."
    assert await read("http://127.0.0.1:8765/api/v1/settings") == "Error: only the usual web ports are opened."
    assert await read("http://localhost/") == "Error: only public websites can be read."
