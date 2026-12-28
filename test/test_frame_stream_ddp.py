"""DDP packets, frame reassembly, and the receiver's frame pacing."""

import importlib.util
import random
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from src.frame_stream import ddp
from src.frame_stream.ddp import FrameAssembler, Packetizer, packet_count

ROOT = Path(__file__).resolve().parent.parent
SIZES = [(64, 32), (128, 32), (128, 64), (256, 64), (192, 48), (150, 48), (5, 3)]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


panel_receiver = load_script("panel_receiver")
stream_test = load_script("stream_test")


def picture(size, seed=0):
    return random.Random(seed).randbytes(size[0] * size[1] * 3)


def feed(assembler, packets, now=0.0):
    return [f for f in (assembler.add(p, now) for p in packets) if f is not None]


# --- the format -----------------------------------------------------------

def test_wire_format():
    packets = Packetizer(128, 64).packets(picture((128, 64)))
    assert len(packets) == 18
    assert packets[0][:10] == bytes([0x40, 1, 0x0B, 1, 0, 0, 0, 0, 0x05, 0xA0])
    assert [p[0] & 1 for p in packets] == [0] * 17 + [1]
    assert [p[1] for p in packets] == [i % 15 + 1 for i in range(18)]
    assert max(map(len, packets)) == 1450  # fits an Ethernet frame


@pytest.mark.parametrize("size", SIZES)
def test_round_trip(size):
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    for number in range(40):
        frame = picture(size, number)
        assert feed(assembler, sender.packets(frame), number / 60) == [frame]
    assert (assembler.complete, assembler.incomplete, assembler.malformed) == (40, 0, 0)


@pytest.mark.parametrize("count", range(1, 61))
def test_fifteen_frames_in_a_row_never_share_a_key(count):
    sender = Packetizer(480, count)
    assert packet_count(480, count) == count
    keys = [ddp.HEADER.unpack_from(sender.packets(bytes(sender.frame_bytes))[0])[1]
            for _ in range(15)]
    assert sorted(keys) == list(range(1, 16))


def test_packetizer_rejects_the_wrong_size():
    with pytest.raises(ValueError):
        Packetizer(64, 32).packets(b"\0" * 10)
    with pytest.raises(ValueError):
        Packetizer(0, 32)


# --- lost, repeated, out of order -----------------------------------------

@pytest.mark.parametrize("size", SIZES)
def test_a_lost_packet_loses_only_that_frame(size):
    count = packet_count(*size)
    for missing in range(count):
        sender, assembler = Packetizer(*size), FrameAssembler(*size)
        first, second, third = (sender.packets(picture(size, i)) for i in range(3))
        del second[missing]
        assert feed(assembler, first) == [picture(size, 0)]
        assert feed(assembler, second) == []
        assert feed(assembler, third) == [picture(size, 2)]
        # A one-packet frame that is lost leaves nothing to count.
        assert assembler.incomplete == (1 if count > 1 else 0)


def test_repeated_packets_change_nothing():
    size = (128, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    packets = sender.packets(picture(size))
    assert feed(assembler, [p for p in packets for _ in range(2)]) == [picture(size)]
    assert feed(assembler, packets) == []
    assert (assembler.complete, assembler.incomplete) == (1, 0)


def test_out_of_order_packets():
    size = (256, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    for number in range(20):
        packets = sender.packets(picture(size, number))
        random.Random(number).shuffle(packets)
        assert feed(assembler, packets, number / 60) == [picture(size, number)]


def test_two_frames_overlapping():
    size = (192, 48)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    one, two = sender.packets(picture(size, 1)), sender.packets(picture(size, 2))
    assert feed(assembler, one[:-1] + two[:3] + one[-1:] + two[3:]) == [
        picture(size, 1), picture(size, 2)]


@pytest.mark.parametrize("size", SIZES)
def test_heavy_loss_never_mixes_frames(size):
    rng = random.Random(1)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    frames = [picture(size, i) for i in range(300)]
    shown = []
    for number, frame in enumerate(frames):
        packets = [p for p in sender.packets(frame) if rng.random() > 0.05]
        shown += feed(assembler, packets, number / 60)
    places = [frames.index(f) for f in shown]  # ValueError if one was mixed
    assert shown and places == sorted(places)


def test_a_reused_key_after_a_long_loss_is_a_new_frame():
    size = (128, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    assert feed(assembler, sender.packets(picture(size, 0)), 0.0)
    for _ in range(14):
        sender.packets(picture(size))
    assert feed(assembler, sender.packets(picture(size, 1)), 0.25) == [picture(size, 1)]


def test_unnumbered_packets_still_work():
    size = (128, 32)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    for number in range(3):
        packets = [p[:1] + b"\0" + p[2:] for p in sender.packets(picture(size, number))]
        if number == 1:
            packets.pop()
        assert feed(assembler, packets) == ([] if number == 1 else [picture(size, number)])
    assert assembler.incomplete == 1


# --- malformed ------------------------------------------------------------

def packet(flags=0x40, seq=1, kind=0x0B, dest=1, offset=0, length=1440, data=None):
    return struct.pack(">BBBBIH", flags, seq, kind, dest, offset, length) + (
        bytes(length) if data is None else data)


@pytest.mark.parametrize("raw", [
    b"", b"\x40", packet()[:9], packet()[:-1], packet() + b"\0",
    packet(flags=0x00), packet(flags=0x80),
    packet(flags=0x42), packet(flags=0x44), packet(flags=0x48),
    packet(kind=0x1B), packet(dest=250),
    packet(offset=7), packet(offset=1440 * 18), packet(offset=0xFFFFFFFF),
    packet(length=100), packet(length=0), packet(length=65535, data=b"\0" * 1440),
    packet(flags=0x41),  # "last packet", where this picture does not end
])
def test_malformed_packets_are_ignored(raw):
    assembler = FrameAssembler(128, 64)
    assert assembler.add(raw, 0.0) is None
    assert (assembler.malformed, assembler.incomplete) == (1, 0)
    assert feed(assembler, Packetizer(128, 64).packets(picture((128, 64))))


def test_the_other_accepted_forms():
    size = (64, 32)
    packets = Packetizer(*size).packets(picture(size))
    timecoded = [bytes([p[0] | 0x10]) + p[1:10] + b"time" + p[10:] for p in packets]
    legacy = [p[:2] + b"\x01" + p[3:] for p in packets]
    for variant in (timecoded, legacy):
        assert feed(FrameAssembler(*size), variant) == [picture(size)]


def test_a_sender_set_to_another_size_shows_nothing():
    assembler = FrameAssembler(128, 64)
    for size in ((128, 32), (256, 64)):
        assert feed(assembler, Packetizer(*size).packets(picture(size))) == []
    assert assembler.malformed


# --- the receiver ---------------------------------------------------------

def simulate(arrivals, size=(64, 32), refresh=1 / 120, until=None):
    """Play frames arriving at the given times; returns (receiver, show times)."""
    receiver = panel_receiver.Receiver("10.0.0.1", *size)
    sender = Packetizer(*size)
    pending = [(at, sender.packets(picture(size, i % 5)))
               for i, at in enumerate(sorted(arrivals))]
    until = until or pending[-1][0] + 1
    shown, now = [], 0.0
    while now < until:
        while pending and pending[0][0] <= now:
            for raw in pending.pop(0)[1]:
                receiver.handle(raw, "10.0.0.1", now)
        if receiver.next_frame(now) is not None:
            shown.append(now)
        now += refresh
    return receiver, shown


def test_only_the_server_is_listened_to():
    size = (64, 32)
    receiver = panel_receiver.Receiver("10.0.0.1", *size)
    for raw in Packetizer(*size).packets(picture(size)):
        receiver.handle(raw, "10.0.0.2", 0.0)
    assert receiver.assembler.complete == 0
    assert receiver.refused == packet_count(*size)
    assert "not from 10.0.0.1" in receiver.report()


@pytest.mark.parametrize("fps", [30, 60])
def test_the_reserve_smooths_uneven_arrival(fps):
    rng = random.Random(fps)
    arrivals = [i / fps + rng.uniform(0, 1.2 / fps) for i in range(fps * 10)]
    receiver, shown = simulate(arrivals, until=9.9)
    assert receiver.playout.late == receiver.playout.skipped == 0
    gaps = [b - a for a, b in zip(shown[fps:], shown[fps + 1:])]
    assert max(gaps) <= 1 / fps + 1.01 / 120
    assert min(gaps) >= 1 / fps - 1.01 / 120


def test_a_stall_is_counted_and_recovered_from():
    arrivals = [i / 30 for i in range(300) if not 100 <= i < 110]
    receiver, shown = simulate(arrivals)
    assert receiver.playout.late == 1
    assert len(shown) == 290
    assert receiver.playout.longest_gap == pytest.approx(11 / 30, abs=0.02)


def test_a_burst_does_not_build_up_delay():
    arrivals = [max(i / 60, 2.0) if 60 <= i < 120 else i / 60 for i in range(600)]
    receiver, _ = simulate(arrivals, until=9.9)
    assert receiver.playout.skipped > 0
    assert len(receiver.playout.queue) <= 3


def test_a_still_picture_is_shown_at_once():
    receiver, shown = simulate([1.0, 2.0, 3.0, 4.0])
    assert shown == pytest.approx([1.1, 2.1, 3.1, 4.1], abs=0.02)
    assert receiver.playout.late == 0


def test_motion_after_a_still_picture_keeps_every_frame():
    arrivals = [float(i) for i in range(30)] + [29.5 + i / 60 for i in range(300)]
    receiver, shown = simulate(arrivals)
    assert receiver.playout.skipped == receiver.playout.late == 0
    assert len(shown) == 330


def test_no_signal_after_five_seconds_then_recovery():
    receiver, _ = simulate([0.0, 0.1])
    assert not receiver.signal_lost(5.0)
    assert receiver.signal_lost(5.2)
    assert not receiver.signal_lost(6.0)  # said once
    assert "frames shown:       2" in receiver.report()
    assert receiver.report() is None  # counted afresh
    size = (64, 32)
    for raw in Packetizer(*size).packets(picture(size)):
        receiver.handle(raw, "10.0.0.1", 9.0)
    assert receiver.next_frame(9.2) == picture(size)


# --- the test pattern -----------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
def test_pattern_fits_every_size(size):
    pattern = stream_test.Pattern(*size)
    assert pattern.frame(0, 30).size == pattern.frame(100000, 30).size == size


def test_pattern_moves_at_one_speed():
    pattern = stream_test.Pattern(128, 64)
    top = (1, 1, 127, 40)
    assert (pattern.frame(30, 30).crop(top).tobytes()
            == pattern.frame(60, 60).crop(top).tobytes())
    assert (pattern.frame(1, 30).crop(top).tobytes()
            != pattern.frame(2, 30).crop(top).tobytes())


def test_the_sender_needs_no_panel_library():
    code = ("import sys, runpy; sys.modules['rgbmatrix'] = None;"
            "runpy.run_path('scripts/stream_test.py', run_name='x');"
            "assert 'src.display_manager' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
