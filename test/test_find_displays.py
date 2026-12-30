"""Finding displays on the home network."""

import ipaddress
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src.frame_stream import find
from src.frame_stream.ddp import parse_packet, parse_status, status_packet, status_query


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(find, "ASK_AGAIN_SECONDS", 0.2)


@pytest.mark.parametrize("addresses,network", [
    (("192.168.1.50",), "192.168.1.0/24"),
    (("", "10.0.30.29"), "10.0.30.0/24"),
    (("ledpi.local", None, "172.16.4.9"), "172.16.4.0/24"),
    (("10.0.0.1", "192.168.1.1"), "10.0.0.0/24"),
    (("127.0.0.1", "169.254.1.1", "0.0.0.0", "8.8.8.8", "::1", 5), None)])
def test_only_home_networks_are_searched(addresses, network):
    assert find.home_network(*addresses) == (network and ipaddress.ip_network(network))


def test_a_query_is_neither_a_picture_nor_a_status():
    assert parse_packet(status_query(), 128 * 32 * 3) is None
    assert parse_status(status_query()) is None


@pytest.fixture
def web(monkeypatch):
    """Web servers on addresses of this computer; returns what each says."""
    says = {"127.0.0.1": {}}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(says.get(self.client_address[0]) or says["127.0.0.1"]).encode())

        def log_message(self, *_args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ask = find.wled._ask
    monkeypatch.setattr(find.wled, "_ask", lambda address, path, **kw: ask(address, path, **kw)
                        if ":" in address else ask_at(f"{address}:{server.server_port}", path))

    def ask_at(address, path):
        import urllib.request
        with urllib.request.urlopen(f"http://{address}/json/{path}", timeout=3) as answer:
            return json.loads(answer.read())
    yield says, server.server_port
    server.shutdown()
    server.server_close()


BOARD = {"brand": "WLED", "name": "Shelf", "release": "ESP32-S3_Waveshare_HUB75",
         "leds": {"matrix": {"w": 128, "h": 32}}}


@pytest.mark.parametrize("info,shown", [
    (BOARD, True), ({**BOARD, "leds": {"count": 60}}, True),  # new: no panels set up yet
    ({**BOARD, "release": "ESP32"}, True), ({**BOARD, "release": "ESP32", "leds": {"count": 60}}, False),
    ({**BOARD, "leds": "odd", "name": None}, True), ({"brand": "router"}, False), ({}, False)])
def test_wled_with_panels_is_found_and_light_strips_are_not(web, info, shown):
    says, port = web
    says["127.0.0.1"] = info
    # Closed ports and other addresses are quietly nothing.
    found = find.search(ipaddress.ip_network("127.0.0.0/30"), free_udp_port(), port)
    assert [d["address"] for d in found] == (["127.0.0.1"] if shown else [])
    if info is BOARD:
        assert found == [{"address": "127.0.0.1", "name": "Shelf", "kind": "WLED", "width": 128,
                          "height": 32, "device": "esp32-s3-waveshare"}]


def test_a_web_server_that_never_finishes_does_not_hold_up_the_search(monkeypatch):
    monkeypatch.setattr(find, "WEB_SECONDS", 0.3)
    stop = threading.Event()

    def ask(address):
        if address == "slow":
            stop.wait(10)
        return BOARD
    monkeypatch.setattr(find.wled, "ask_info", ask)
    start = time.monotonic()
    try:
        assert [d["address"] for d in find._wled_boards(["slow", "a"])] == ["a"]
        assert time.monotonic() - start < 3
    finally:
        stop.set()


def test_an_answer_that_trickles_in_is_given_up(monkeypatch):
    monkeypatch.setattr(find.wled, "MAX_SECONDS", 0.3)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b" ")
                    time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, *_args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    get = find.wled.requests.Session.request
    monkeypatch.setattr(find.wled.requests.Session, "request", lambda self, method, url, **kw: get(
        self, method, url.replace("127.0.0.1", f"127.0.0.1:{server.server_port}"), **kw))
    try:
        with pytest.raises(find.wled.WledError, match="too slowly"):
            find.wled.ask_info("127.0.0.1")
    finally:
        server.shutdown()
        server.server_close()


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.parametrize("yours", [True, False, None])
def test_a_ledmatrix_display_is_found(yours):
    status = {"width": 192, "height": 48, "model": "Raspberry Pi 4 Model B Rev 1.5"}
    if yours is not None:
        status["yours"] = yours
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(5)

        def answer():
            raw, sender = sock.recvfrom(2048)
            assert raw == status_query()
            sock.sendto(b"noise", sender)
            sock.sendto(status_packet(status), sender)
        thread = threading.Thread(target=answer)
        thread.start()
        found = find._ledmatrix(["127.0.0.1"], sock.getsockname()[1])
        thread.join()
    assert found == [{"address": "127.0.0.1", "kind": "LEDMatrix", "device": "pi-4", "width": 192,
                      "height": 48, "name": "Raspberry Pi 4 Model B Rev 1.5",
                      "other_server": yours is False}]


@pytest.fixture
def client(monkeypatch):
    from flask import Flask
    from web_interface.blueprints.api_v3 import api_v3, misc
    app = Flask(__name__)
    app.register_blueprint(api_v3, url_prefix="/api/v3")
    monkeypatch.setattr(misc, "_own_address", lambda: None)
    searched = []

    def search(network, port):
        searched.append((str(network), port))
        return [{"address": "10.0.0.9"}]
    monkeypatch.setattr(misc.find, "search", search)
    client = app.test_client()
    client.searched, client.misc = searched, misc
    return client


def test_the_network_is_the_typed_one_or_the_pages(client):
    def post(host, **body):
        return client.post("/api/v3/display/find", json=body, headers={"Host": host})
    answer = post("192.168.1.5:5000", address="10.0.0.1", port=4050).get_json()["data"]
    assert answer == {"searched": "10.0.0.1 to 10.0.0.254", "displays": [{"address": "10.0.0.9"}]}
    post("192.168.1.5:5000", address="", port="odd")
    post("192.168.1.5")
    assert client.searched == [("10.0.0.0/24", 4050)] + [("192.168.1.0/24", 4048)] * 2
    refused = post("localhost:5000")
    assert refused.status_code == 400 and "Type any address" in refused.get_json()["message"]


def test_one_search_at_a_time_and_a_failure_is_no_dead_end(client, monkeypatch):
    def post():
        return client.post("/api/v3/display/find", json={"address": "10.0.0.1"}).status_code
    with client.misc._finding:
        assert post() == 409

    def broken(*_args):
        raise OSError("no sockets left")
    monkeypatch.setattr(client.misc.find, "search", broken)
    assert post() == 503 and post() == 503
