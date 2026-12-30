"""A WLED display's settings, read and corrected over HTTP."""
import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src.frame_stream import wled

INFO = {'brand': 'WLED', 'name': 'WLED', 'ver': '16.1.0', 'release': 'ESP32-S3_Waveshare_HUB75',
        'freeheap': 180676, 'uptime': 307, 'live': True, 'wifi': {'signal': 98},
        'leds': {'matrix': {'w': 128, 'h': 32}}}
CFG = {'hw': {'led': {
    'total': 4096, 'maxpwr': 0, 'fps': 0, 'cb': 0,
    'matrix': {'mpc': 1, 'panels': [{'b': True, 'r': True, 'v': False, 's': False,
                                     'x': 0, 'y': 0, 'h': 32, 'w': 128}]},
    'ins': [{'start': 0, 'len': 4096, 'pin': [64, 32, 2, 1, 1], 'type': 65, 'order': 1,
             'maxpwr': 0}]}},
    'if': {'live': {'en': True, 'no-gc': False}}}
WIDE = wled.Panels(64, 32, 2, 1)
SQUARE = wled.Panels(64, 32, 1, 2)


@pytest.fixture
def board(monkeypatch):
    """A stand-in for WLED on this machine."""
    answers = {'info': copy.deepcopy(INFO), 'cfg': copy.deepcopy(CFG),
               'state': {'on': True, 'bri': 60}}
    board = type('Board', (), {'answers': answers, 'sent': [], 'status': 200, 'raw': None})()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, body):
            self.send_response(board.status)
            if board.status == 302:
                self.send_header('Location', '/json/info')
            self.end_headers()
            self.wfile.write(board.raw or json.dumps(body).encode())

        def do_GET(self):
            self._answer(answers[self.path.rsplit('/', 1)[1]])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            board.sent.append((self.path, body))
            self._answer({'success': True})

        def log_message(self, *_args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = wled.requests.Session.request
    monkeypatch.setattr(wled.requests.Session, 'request', lambda self, method, url, **kwargs: real(
        self, method, url.replace('//127.0.0.1/', f'//127.0.0.1:{server.server_port}/'), **kwargs))
    yield board
    server.shutdown()
    server.server_close()


def look(size=(128, 32), panels=WIDE):
    return wled.look('127.0.0.1', *size, panels)


def test_a_display_that_is_set_up_well(board):
    found = look()
    assert found['problems'] == [] and found['can_set_up'] and found['receiving']
    assert (found['signal'], found['free_memory'], found['brightness']) == (98, 180676, 60)


def test_the_board_it_runs_on(board):
    assert look()['device'] == 'esp32-s3-waveshare'
    for release, device in (('ESP32-S3_16MB_opi_HUB75', 'esp32-s3-wled'), ('ESP32', ''), (None, '')):
        board.answers['info']['release'] = release
        assert look()['device'] == device


def test_a_new_wled_is_corrected(board):
    led = board.answers['cfg']['hw']['led']
    led.update(maxpwr=850, fps=42)
    board.answers['cfg']['if']['live'] = {'en': False, 'no-gc': True}
    assert len(look()['problems']) == 4
    wled.set_up('127.0.0.1', 128, 32, WIDE)
    [(path, sent)] = board.sent
    assert path == '/json/cfg' and sent['rb'] is False
    assert sent['if'] == {'live': {'en': True, 'no-gc': False}}
    # The rest of the LED settings goes back as it was: WLED resets what is missing.
    # Except the outputs, which didn't change: each time costs WLED memory.
    expected = {**CFG['hw']['led'], 'maxpwr': 0, 'fps': 0}
    del expected['ins']
    assert sent['hw']['led'] == expected


def test_paired_remotes_are_kept_and_the_wifi_is_not_touched(board):
    board.answers['cfg']['nw'] = {'linked_remote': ['aabbccddeeff'], 'ins': [{'ssid': 'home'}]}
    wled.set_up('127.0.0.1', 128, 32, WIDE)
    assert board.sent[0][1]['nw'] == {'linked_remote': ['aabbccddeeff']}


def test_an_answer_that_stops_halfway(board, monkeypatch):
    def broken(*_args, **_kwargs):
        raise wled.urllib3.exceptions.ProtocolError('cut off')
    monkeypatch.setattr(wled.urllib3.response.HTTPResponse, 'read1', broken)
    with pytest.raises(wled.WledError, match="can't be reached"):
        look()


def test_a_limit_on_the_output_itself_needs_a_restart(board):
    board.answers['cfg']['hw']['led']['ins'][0]['maxpwr'] = 850
    wled.set_up('127.0.0.1', 128, 32, WIDE)
    sent = board.sent[0][1]
    assert sent['rb'] is True and sent['hw']['led']['ins'][0]['maxpwr'] == 0


def test_other_panels_restart_it_and_keep_which_way_is_up(board):
    assert '128x32, but the picture is 64x64' in look((64, 64), SQUARE)['problems'][0]
    wled.set_up('127.0.0.1', 64, 64, SQUARE)
    sent = board.sent[0][1]
    assert sent['rb'] is True
    assert sent['hw']['led']['ins'][0]['pin'] == [64, 32, 2, 2, 1]
    panel = sent['hw']['led']['matrix']['panels'][0]
    assert (panel['w'], panel['h'], panel['b'], panel['r']) == (64, 64, True, True)


def test_the_same_size_from_panels_arranged_differently(board):
    board.answers['cfg']['hw']['led']['ins'][0]['pin'] = [32, 32, 4, 1, 4]
    assert 'arranged differently' in look()['problems'][0]


def test_a_row_of_panels_as_wleds_own_page_saves_it(board):
    board.answers['cfg']['hw']['led']['ins'][0]['pin'] = [64, 32, 2, 1, 2]
    assert look()['problems'] == []


def test_more_panels_than_wled_drives(board):
    with pytest.raises(wled.WledError, match='at most 4'):
        wled.set_up('127.0.0.1', 320, 32, wled.Panels(64, 32, 5, 1))
    assert not board.sent


def test_a_size_whose_panels_are_unknown_is_left_to_the_user(board):
    with pytest.raises(wled.WledError, match='64x64'):
        wled.set_up('127.0.0.1', 64, 64, None)
    assert not board.sent


def test_an_led_strip_is_left_alone(board):
    board.answers['cfg']['hw']['led']['ins'][0]['type'] = 22
    assert look()['can_set_up'] is False
    with pytest.raises(wled.WledError, match='HUB75'):
        wled.set_up('127.0.0.1', 128, 32, WIDE)
    assert not board.sent


def test_brightness(board):
    wled.set_brightness('127.0.0.1', 90)
    assert board.sent == [('/json/state', {'on': True, 'bri': 90})]


def test_something_else_is_not_wled(board):
    board.answers['info'] = {'brand': 'other'}
    assert look() is None


@pytest.mark.parametrize('status, raw, said', [
    (401, None, 'PIN'), (500, None, '500'), (302, None, '302'), (200, b'<html>', "can't be read"),
    (200, b'[1]', "can't be read"), (200, b'"' + b'x' * wled.MAX_ANSWER + b'"', 'too long')])
def test_bad_answers_are_a_sentence(board, status, raw, said):
    board.status, board.raw = status, raw
    with pytest.raises(wled.WledError, match=said):
        look()


@pytest.mark.parametrize('address', ['a/b', 'user@host', 'a:80', ''])
def test_only_a_plain_address_is_asked(address):
    with pytest.raises(wled.WledError, match='not an address'):
        wled.look(address, 128, 32, WIDE)


@pytest.mark.parametrize('hardware, panels', [
    ({'rows': 32, 'cols': 64, 'chain_length': 2, 'parallel': 1}, WIDE),
    ({'rows': 32, 'cols': 64, 'chain_length': 2, 'parallel': 1, 'orientation': '180'}, None),
    ({'rows': 32, 'cols': 64, 'chain_length': 0, 'parallel': 1}, None),
    ({'rows': 'x'}, None), ({}, None)])
def test_the_panels_come_from_the_settings(hardware, panels):
    assert wled.panels_from({'display': {'hardware': hardware}}) == panels
