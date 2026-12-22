import pytest

import network


def _row(label, lost=0, jitter=1.0, avg=20.0, sent=20):
    return {"label": label, "sent": sent, "lost": lost, "avg": avg, "jitter": jitter}


def _dns_row(ok=8, avg=10.0, current=True, **extra):
    return {"label": "Current DNS", "ip": "192.0.2.1", "current": current, "ok": ok, "failed": 8 - ok,
            "avg": avg if ok else None, **extra}


@pytest.fixture(autouse=True)
def ipv4(monkeypatch):
    monkeypatch.setattr(network, "_ipv6_only", lambda: False, raising=False)


def test_one_lost_packet_of_forty_is_not_unstable():
    rows = [_row("Cloudflare", lost=1), _row("Google")]

    assert network._stability_verdict(rows)[0] == "warn"


def test_one_packet_lost_by_the_router_alone_is_still_stable():
    rows = [_row("Home router", lost=1), _row("Cloudflare"), _row("Google")]

    assert network._stability_verdict(rows)[0] == "ok"


def test_loss_on_the_router_and_beyond_is_blamed_on_the_home_network():
    rows = [_row("Home router", lost=3), _row("Cloudflare", lost=3), _row("Google", lost=2)]

    assert "home network" in network._stability_verdict(rows)[1]


def test_no_ping_replies_while_dns_answers_is_not_reported_as_down():
    rows = [_row("Cloudflare", lost=20, avg=None, jitter=None)]

    level, text = network._stability_verdict(rows, dns_answers=True)

    assert level == "warn" and "down" not in text


def test_no_replies_at_all_is_reported_as_down():
    rows = [_row("Cloudflare", lost=20, avg=None, jitter=None)]

    assert network._stability_verdict(rows)[0] == "bad"


def test_ipv6_only_connection_is_not_reported_as_broken(monkeypatch):
    monkeypatch.setattr(network, "_ipv6_only", lambda: True)
    rows = [_row("Cloudflare", lost=20, avg=None, jitter=None)]

    assert network._stability_verdict(rows)[0] == "info"
    assert network._dns_verdict([_dns_row(ok=0)], [])[0] == "info"


def test_intermittent_dns_answers_are_not_reported_as_no_answer():
    level, text = network._dns_verdict([_dns_row(ok=5)], ["192.0.2.1"])

    assert level == "warn" and "No DNS server responded" not in text


class FakeSocket:
    routes = set()

    def __init__(self, family, kind):
        self.family = family

    def connect(self, address):
        if self.family not in self.routes:
            raise OSError("unreachable")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


@pytest.mark.parametrize("routes, expected", [({"v6"}, True), ({"v4", "v6"}, False), (set(), False)])
def test_ipv6_only_detection(monkeypatch, routes, expected):
    monkeypatch.undo()
    families = {"v4": network.socket.AF_INET, "v6": network.socket.AF_INET6}
    monkeypatch.setattr(FakeSocket, "routes", {families[r] for r in routes})
    monkeypatch.setattr(network.socket, "socket", FakeSocket)

    assert network._ipv6_only() is expected
