"""MedRad's address and the medrad-agent:// pairing link."""

from medrad_agent.links import normalize_server, parse_link


def test_addresses():
    assert normalize_server("medrad.example.com") == "https://medrad.example.com"
    assert normalize_server("https://medrad.example.com/") == "https://medrad.example.com"
    assert normalize_server("https://medrad.example.com:8443") == "https://medrad.example.com:8443"
    assert normalize_server("http://localhost:8000") == "http://localhost:8000"


def test_unsafe_addresses_are_refused():
    assert normalize_server("") is None
    assert normalize_server("http://medrad.example.com") is None  # never unencrypted off this machine
    assert normalize_server("ftp://medrad.example.com") is None
    assert normalize_server("https://user:pw@medrad.example.com") is None
    assert normalize_server("https://medrad.example.com/?x=1") is None
    assert normalize_server("https://medrad.example.com:notaport") is None


def test_pairing_link():
    link = parse_link("medrad-agent://pair?server=https%3A%2F%2Fmedrad.example.com&code=ABCD-2345")
    assert link == {"code": "ABCD-2345", "server": "https://medrad.example.com"}
    assert parse_link("medrad-agent://pair/?code=WXYZ-2345") == {"code": "WXYZ-2345", "server": ""}


def test_other_links_are_ignored():
    assert parse_link("https://medrad.example.com") is None
    assert parse_link("medrad-agent://delete?code=x") is None
    assert parse_link("medrad-agent://pair?server=http%3A%2F%2Fevil.example&code=AAAA-BBBB")["server"] == ""


def test_wake_link():
    from medrad_agent.links import is_wake_link

    assert is_wake_link("medrad-agent://wake")
    assert is_wake_link("MEDRAD-AGENT://wake/")
    assert not is_wake_link("medrad-agent://pair?code=ABCD-2345")
    assert not is_wake_link("https://wake")
    assert not is_wake_link("")
    assert parse_link("medrad-agent://wake") is None  # never fills in the pairing screen
