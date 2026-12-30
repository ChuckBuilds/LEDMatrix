"""Finds displays on the home network, for the web interface.

Every address of one network is asked directly. WLED also announces itself
(mDNS), but that stops at the edge of a network and doesn't reach a container.
"""

import ipaddress
import select
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Iterable, List, Optional

from src.frame_stream import wled
from src.frame_stream.ddp import parse_status, status_query
from src.frame_stream.devices import raspberry_pi, running_wled

CONNECT_SECONDS = 1.5  # Wi-Fi boards that save power can take a second
ANSWER_SECONDS = 1.5
ASKED_AT_ONCE = 16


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
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for address in addresses:
            try:
                sock.sendto(status_query(), (address, port))
            except OSError:
                continue  # no such device; the others may still answer
        end = time.monotonic() + ANSWER_SECONDS
        while (left := end - time.monotonic()) > 0:
            sock.settimeout(left)
            try:
                raw, sender = sock.recvfrom(2048)
            except socket.timeout:
                break
            except OSError:
                continue
            status = parse_status(raw)
            if status is None:
                continue
            found[sender[0]] = {
                'address': sender[0], 'kind': 'LEDMatrix',
                'name': str(status.get('model') or 'LEDMatrix display')[:60],
                'device': raspberry_pi(status.get('model')),
                'width': status.get('width'), 'height': status.get('height'),
                'other_server': status.get('yours') is False}
    return list(found.values())


def search(network: ipaddress.IPv4Network, port: int, http_port: int = 80) -> List[Dict[str, Any]]:
    """The displays on ``network``, in the order of their addresses."""
    addresses = [str(ip) for ip in network.hosts()]
    with ThreadPoolExecutor(max_workers=ASKED_AT_ONCE) as pool:
        ours = pool.submit(_ledmatrix, addresses, port)
        boards = [found for found in pool.map(_wled, _web_servers(addresses, http_port)) if found]
        displays = {d['address']: d for d in boards + ours.result()}
    return sorted(displays.values(), key=lambda d: ipaddress.IPv4Address(d['address']))
