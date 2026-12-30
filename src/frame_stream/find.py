"""Finds displays on the home network, for the web interface.

Every address of one network is asked directly. WLED also announces itself
(mDNS), but that stops at the edge of a network and doesn't reach a container.
"""

import ipaddress
import select
import selectors
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Iterable, List, Optional

from src.frame_stream import wled
from src.frame_stream.ddp import parse_status, status_query
from src.frame_stream.devices import raspberry_pi, running_wled

CONNECT_SECONDS = 1.5  # Wi-Fi boards that save power can take a second
ASK_TIMES = 3  # LEDMatrix displays, in case a packet is lost
ASK_AGAIN_SECONDS = 0.8  # longer than a display waits between answers
PER_SOCKET = 16
ASKED_AT_ONCE = 16
WEB_SECONDS = 4.0  # for all web servers together


def home_network(*addresses: Any) -> Optional[ipaddress.IPv4Network]:
    """The /24 around the first of ``addresses`` that is on a home network."""
    for address in addresses:
        try:
            ip = ipaddress.IPv4Address(address if isinstance(address, str) else '')
        except ValueError:
            continue
        if ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified):
            return ipaddress.IPv4Network(f'{ip}/24', strict=False)
    return None


def _web_servers(addresses: Iterable[str], port: int) -> List[str]:
    """Which of the addresses accept a connection on ``port``."""
    waiting = {}
    try:
        for address in addresses:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setblocking(False)
            waiting[sock] = address
            sock.connect_ex((address, port))
        found = []
        poller = select.poll()  # select() can't watch descriptors above 1023
        by_number = {sock.fileno(): sock for sock in waiting}
        for number in by_number:
            poller.register(number, select.POLLOUT)
        end = time.monotonic() + CONNECT_SECONDS
        while by_number and (left := end - time.monotonic()) > 0:
            for number, _ in poller.poll(left * 1000):
                poller.unregister(number)
                sock = by_number.pop(number)
                if not sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
                    found.append(waiting[sock])
        return found
    finally:
        for sock in waiting:
            sock.close()


def _wled(address: str) -> Optional[Dict[str, Any]]:
    """The display if it is WLED with panels; its light strips are none."""
    try:
        info = wled.ask_info(address)
    except wled.WledError:
        return None
    leds = info.get('leds')
    matrix = leds.get('matrix') if isinstance(leds, dict) else None
    device = running_wled(info.get('release'))
    if info.get('brand') != 'WLED' or not (device or matrix):
        return None
    matrix = matrix if isinstance(matrix, dict) else {}
    return {'address': address, 'name': str(info.get('name') or 'WLED')[:60], 'kind': 'WLED',
            'device': device, 'width': matrix.get('w'), 'height': matrix.get('h')}


def _ledmatrix(addresses: Iterable[str], port: int) -> List[Dict[str, Any]]:
    """The devices that show the picture of a LEDMatrix."""
    found: Dict[str, Dict[str, Any]] = {}
    addresses = list(addresses)
    with selectors.DefaultSelector() as answers:
        try:
            # A question to an address without a device waits in its socket for
            # seconds. Through one socket they would leave no room for the rest.
            for first in range(0, len(addresses), PER_SOCKET):
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                answers.register(sock, selectors.EVENT_READ, addresses[first:first + PER_SOCKET])
                sock.setblocking(False)
            for _ in range(ASK_TIMES):
                for key in answers.get_map().values():
                    for address in key.data:
                        if address not in found:
                            try:
                                key.fileobj.sendto(status_query(), (address, port))
                            except OSError:
                                continue  # no such device; the others may still answer
                end = time.monotonic() + ASK_AGAIN_SECONDS
                while (left := end - time.monotonic()) > 0:
                    for key, _ in answers.select(left):
                        display = _answer(key.fileobj)
                        if display:
                            found[display['address']] = display
        finally:
            for key in list(answers.get_map().values()):
                key.fileobj.close()
    return list(found.values())


def _answer(sock: Any) -> Optional[Dict[str, Any]]:
    """The display whose status has arrived, or None for anything else."""
    try:
        raw, (address, _) = sock.recvfrom(2048)
    except OSError:
        return None
    status = parse_status(raw)
    if status is None:
        return None
    return {'address': address, 'kind': 'LEDMatrix',
            'name': str(status.get('model') or 'LEDMatrix display')[:60],
            'device': raspberry_pi(status.get('model')),
            'width': status.get('width'), 'height': status.get('height'),
            'other_server': status.get('yours') is False}


def _wled_boards(addresses: Iterable[str]) -> List[Dict[str, Any]]:
    """The WLED displays among web servers, as far as they answer in time.

    Whatever else has a web server here may answer slowly without end. Such a
    thread is left behind; wled.py ends it a little later.
    """
    waiting = list(addresses)
    found: List[Dict[str, Any]] = []
    end = time.monotonic() + WEB_SECONDS

    def work() -> None:
        while waiting and time.monotonic() < end:
            try:
                address = waiting.pop()
            except IndexError:
                return  # another thread took the last one
            display = _wled(address)
            if display:
                found.append(display)
    threads = [threading.Thread(target=work, daemon=True, name='find-wled')
               for _ in range(min(ASKED_AT_ONCE, len(waiting)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(max(0.0, end - time.monotonic()))
    return list(found)


def search(network: ipaddress.IPv4Network, port: int, http_port: int = 80) -> List[Dict[str, Any]]:
    """The displays on ``network``, in the order of their addresses."""
    addresses = [str(ip) for ip in network.hosts()]
    with ThreadPoolExecutor(max_workers=1) as pool:
        ours = pool.submit(_ledmatrix, addresses, port)
        boards = _wled_boards(_web_servers(addresses, http_port))
        displays = {d['address']: d for d in boards + ours.result()}
    return sorted(displays.values(), key=lambda d: ipaddress.IPv4Address(d['address']))
