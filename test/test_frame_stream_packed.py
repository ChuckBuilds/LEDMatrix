"""Compressed pictures between LEDMatrix devices, and the buffer that goes with them."""
import random
import struct
import zlib
from collections import deque

import pytest

from src.frame_stream import network_matrix, packed
from src.frame_stream.ddp import FrameAssembler, Packetizer, parse_status, status_packet
from src.frame_stream.receiver import Playout, Receiver
from src.frame_stream.settings import NetworkOutput

SIZE = (64, 32)
BYTES = SIZE[0] * SIZE[1] * 3


def noise(seed=0, size=SIZE):
    """A picture that can't be compressed: several packets."""
    return random.Random(seed).randbytes(size[0] * size[1] * 3)


def send(packer, rgb, now=0.0):
    return packer.packets(packed.compress(rgb), now)


# -- the format ---------------------------------------------------------------

def test_a_plain_picture_is_one_packet_and_arrives_unchanged():
    size = (512, 64)
    rgb = bytes(size[0] * size[1] * 3 - 3) + b"\x01\x02\x03"
    packets = send(packed.Packer(*size), rgb, 12.5)
    assert len(packets) == 1
    frame = packed.Unpacker(*size).add(packets[0])
    assert frame.rgb == rgb and frame.sent == 12.5


def test_parts_in_any_order_and_repeated():
    unpacker, packets = packed.Unpacker(*SIZE), send(packed.Packer(*SIZE), noise())
    assert len(packets) == 5
    packets = packets[::-1]
    found = [unpacker.add(raw) for raw in (packets[0], *packets, *packets)]
    assert [frame.rgb for frame in found if frame] == [noise()]
    assert (unpacker.complete, unpacker.incomplete, unpacker.malformed) == (1, 0, 0)


def test_lost_frames_are_counted_also_when_nothing_of_them_arrived():
    unpacker, packer = packed.Unpacker(*SIZE), packed.Packer(*SIZE)
    frames = [send(packer, noise(n)) for n in range(6)]
    shown = [unpacker.add(raw) for raw in
             (*frames[0], *frames[1][:-1], *frames[4], *frames[3], *frames[5])]
    assert [f.rgb for f in shown if f] == [noise(0), noise(4), noise(5)]
    assert unpacker.incomplete == 3


def test_a_restarted_server_is_followed():
    unpacker = packed.Unpacker(*SIZE)
    first, second = packed.Packer(*SIZE), packed.Packer(*SIZE)
    for n in range(5):
        for raw in send(first, noise(n)):
            unpacker.add(raw)
    assert [f.rgb for f in map(unpacker.add, send(second, noise(9))) if f] == [noise(9)]
    assert unpacker.incomplete == 0


def test_what_is_not_a_picture_of_this_size_is_refused():
    good = send(packed.Packer(*SIZE), bytes(BYTES))[0]
    bomb = packed.Packer(*SIZE).packets(zlib.compress(bytes(50_000_000), 9)[:1400])
    bad = [good[:10], good[:packed.HEADER.size], good[:-4], *bomb,
           send(packed.Packer(32, 64), bytes(BYTES))[0],
           packed.Packer(*SIZE).packets(packed.compress(bytes(BYTES - 3)))[0],
           packed.Packer(*SIZE).packets(b"not compressed")[0],
           good + bytes(packed.BYTES_PER_PART),
           good[:26] + struct.pack(">H", 60000) + good[28:],  # would be kept until complete
           good[:24] + struct.pack(">HH", 3, 2) + good[28:]]
    for raw in bad:
        unpacker = packed.Unpacker(*SIZE)
        assert unpacker.add(raw) is None and unpacker.malformed == 1, raw[:40]


def test_memory_stays_bounded():
    unpacker, packer = packed.Unpacker(*SIZE), packed.Packer(*SIZE)
    for n in range(50):
        unpacker.add(send(packer, noise(n))[0])
    assert len(unpacker._partials) <= packed.MAX_PARTIALS


def test_others_take_it_for_nothing():
    raw = send(packed.Packer(*SIZE), bytes(BYTES))[0]
    assembler = FrameAssembler(*SIZE)
    assert assembler.add(raw, 0.0) is None and assembler.malformed == 1
    assert parse_status(raw) is None


# -- who gets it --------------------------------------------------------------

def test_only_a_display_that_says_so_gets_it(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(network_matrix.time, "monotonic", lambda: clock[0])
    display = network_matrix._Display(NetworkOutput("a", 4048, 50), 50, (0, 0, *SIZE), True)
    ours = parse_status(status_packet(Receiver("s", *SIZE).status()))
    assert clock[0] >= display.packed_until  # not before it has answered
    display.answered(ours)
    assert clock[0] < display.packed_until
    clock[0] += network_matrix.PACKED_SECONDS  # silent: may be another device now
    assert clock[0] >= display.packed_until
    for other in ({**ours, "packed": 2}, {**ours, "width": 128},
                  {k: v for k, v in ours.items() if k != "packed"}):
        display.answered(ours)
        display.answered(other)
        assert clock[0] >= display.packed_until


def test_the_receiver_takes_both():
    receiver, packer = Receiver("s", *SIZE), packed.Packer(*SIZE)
    for raw in Packetizer(*SIZE).packets(noise(1)):
        receiver.handle(raw, "s", 5.0)
    for raw in send(packer, noise(2), 77.0):
        receiver.handle(raw, "s", 5.02)
    assert [receiver.next_frame(9.0) for _ in range(2)] == [noise(1), noise(2)]
    receiver.handle(b"LMZ1", "s", 9.0)
    report = receiver.report()
    assert "frames shown:       2" in report and "packets not usable: 1" in report


def test_displays_side_by_side_agree_on_the_delay(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(network_matrix.time, "monotonic", lambda: clock[0])
    matrix = network_matrix.NetworkMatrix.__new__(network_matrix.NetworkMatrix)
    matrix._wide, matrix._wide_here = None, False

    def displays(whole):
        matrix._displays = [
            network_matrix._Display(NetworkOutput(name, 4048, 50), 50,
                                    (0, 0, *SIZE), whole) for name in "ab"]
        return matrix._displays
    ours = Receiver("s", *SIZE).status()
    first, second = displays(whole=False)
    first.answered({**ours, "needs_ms": 340})
    assert matrix._common_delay(clock[0]) == 80  # the other can't wait, or hasn't said so
    second.answered({**ours, "needs_ms": 90})
    assert matrix._common_delay(clock[0]) == 340
    first.answered({**ours, "needs_ms": "x"})
    assert matrix._common_delay(clock[0]) == 90
    for display in displays(whole=True):  # the same picture: each as it needs
        display.answered({**ours, "needs_ms": 340})
    assert matrix._common_delay(clock[0]) == 0


def test_a_display_keeps_to_the_delay_it_is_given():
    receiver, packer = Receiver("s", *SIZE), packed.Packer(*SIZE)
    for n in range(50):
        for raw in packer.packets(packed.compress(bytes(BYTES)), n / 50, 340):
            receiver.handle(raw, "s", 5 + n / 50)
    status = receiver.status()
    assert (status["delay_ms"], status["needs_ms"]) == (340, 80)  # asks for no more itself
    for raw in packer.packets(packed.compress(bytes(BYTES)), 1.0, 60000):
        receiver.handle(raw, "s", 6.0)
    assert receiver.status()["delay_ms"] == 1000 * Playout.MAX_RESERVE_SECONDS


# -- the buffer ---------------------------------------------------------------

def play(frames, hz=100.0, start=0.0):
    """``frames`` is [(number, sent, arrived)]. Returns the playout and [(time, number)]."""
    playout, now, shown = Playout(hz), start, []
    waiting = deque(sorted(frames, key=lambda frame: frame[2]))
    while waiting or playout.queue:
        while waiting and waiting[0][2] <= now + 1e-9:
            number, sent, arrived = waiting.popleft()
            playout.push(number, arrived, sent + 5000, 1, number)  # another clock
        number = playout.pop(now)
        if number is None:
            now += 0.0005
            continue
        playout.drawn(now)
        now = (int(now * hz + 1e-6) + 1) / hz
        playout.shown(now)
        shown.append((now, number))
    return playout, shown


def stalling(sent):
    """When a frame arrives over Wi-Fi as measured on a Pi 4: every 1.3 s nothing for
    0.1 s, three times in a row."""
    at = sent % 1.3
    return sent - at + (int(at / 0.1) + 1) * 0.1 if at < 0.3 else sent + 0.003


@pytest.mark.parametrize("held", [0.1, 0.3])
@pytest.mark.parametrize("fps", [25, 30, 40, 50, 60, 100])
def test_a_network_that_stalls_is_not_seen(fps, held):
    def arrives(sent):
        at = sent % 1.3
        return sent - at + held if at < held else sent + 0.003
    playout, shown = play([(n, n / fps, arrives(n / fps)) for n in range(fps * 20)])
    assert held <= playout.reserve_seconds <= held + 0.06
    settled = [(at, n) for at, n in shown if at > 8]
    assert [n for _, n in settled] == list(range(settled[0][1], fps * 20))  # none is skipped
    holds = [b - a for (a, _), (b, _) in zip(settled, settled[1:])]
    assert max(holds) <= 1 / fps + 0.0201  # a refresh or two, never a stall
    assert playout.late <= 3  # until it knew
    behind = [at - n / fps for at, n in settled]
    assert max(behind) < held + 0.1


def test_the_delay_is_short_on_a_good_network_and_again_after_a_bad_one():
    def arrives(sent):
        return stalling(sent) if 10 <= sent < 20 else sent + 0.003
    frames = [(n, n / 50, arrives(n / 50)) for n in range(50 * 70)]
    playout, shown = play(frames)
    delay = {round(at): at - n / 50 for at, n in shown}
    assert delay[8] < 0.12 and delay[69] < 0.12
    assert playout.reserve_seconds == Playout.RESERVE_SECONDS
    assert playout.late <= 3


def test_a_hopeless_network_does_not_delay_for_ever():
    playout, _ = play([(n, n / 50, n / 50 + (3 if n == 100 else 0.003)) for n in range(400)])
    assert playout.reserve_seconds == Playout.MAX_RESERVE_SECONDS


def test_a_lost_frame_leaves_its_time_to_the_one_before():
    lost = set(range(200, 1000, 7))
    frames = [(n, n / 50, n / 50 + 0.003) for n in range(1000) if n not in lost]
    playout, shown = play(frames)
    off = [at - n / 50 for at, n in shown if n > 100]
    assert max(off) - min(off) < 0.025 and playout.late == playout.skipped == 0


def test_a_still_picture_then_motion():
    sent = [float(n) for n in range(5)] + [4.5 + n / 50 for n in range(200)]
    playout, shown = play([(n, at, at + 0.003) for n, at in enumerate(sent)])
    assert len(shown) == 205 and playout.late == playout.skipped == 0
    assert all(at - sent[n] < 0.13 for at, n in shown)


def test_clocks_that_drift_apart_and_uneven_arrival():
    rng = random.Random(4)
    frames = [(n, n / 50, n * 1.0001 / 50 + rng.uniform(0, 0.02)) for n in range(50 * 120)
              if rng.random() > 0.01]
    playout, shown = play(frames)
    assert playout.late == playout.skipped == 0 and len(shown) == len(frames)
    assert playout.reserve_seconds < 0.085


def test_a_server_that_restarts_while_the_network_stalls():
    playout = Playout(100.0)
    for n in range(100):
        playout.push(n, 50 + n / 50 + 0.3 * (n % 50 == 0), 9000 + n / 50, 1, n)
    assert playout.reserve_seconds > 0.3
    playout.push(100, 53.0, 7.0, 2, 1)  # its clock starts again
    playout.push(101, 53.02, 7.02, 2, 2)
    assert playout.reserve_seconds == Playout.RESERVE_SECONDS
    now, frames = 53.0, []
    while playout.queue:
        now += 0.001
        frame = playout.pop(now)
        if frame is not None:
            frames.append(frame)
            playout.shown(now)
    assert frames[-2:] == [100, 101] and now < 57


@pytest.mark.parametrize("change", [1.0, 1.4])
def test_a_change_held_up_by_a_stall_is_not_held_up_further(change):
    playout, shown = play([(0, 0.0, 1.5), (1, change, 1.5)], start=1.5)
    assert shown[1][0] < 1.5 + Playout.MAX_RESERVE_SECONDS + 0.1


@pytest.mark.parametrize("frames", range(11, 19))
def test_a_slow_last_frame_with_nothing_after_it(frames):
    playout, now = Playout(100.0), 1.0
    for n in range(frames):
        playout.push(n, 1 + n / 100, n / 100, 1, n)
    while playout.queue and now < 5:
        now += 0.0005
        if playout.pop(now) is None:
            continue
        playout.drawn(now)
        now = (int(now * 100 + 1e-6) + (1 if playout.queue else 6)) / 100
        playout.shown(now)
    assert not playout.queue
