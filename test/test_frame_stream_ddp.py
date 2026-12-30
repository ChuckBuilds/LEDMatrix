"""DDP packets, frame reassembly, and the receiver's frame pacing."""

import argparse
import importlib.util
import random
import struct
import subprocess
import sys
from collections import deque
from pathlib import Path

import pytest
from PIL import Image

from src.frame_stream import ddp
from src.frame_stream import receiver as panel_receiver
from src.frame_stream.ddp import FrameAssembler, Packetizer, packet_count

ROOT = Path(__file__).resolve().parent.parent
SIZES = [(64, 32), (128, 32), (128, 64), (256, 64), (192, 48), (150, 48), (5, 3)]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


def test_unnumbered_packets_are_refused():
    """Nothing says which picture they belong to, so two could be mixed."""
    size = (128, 64)
    assembler = FrameAssembler(*size)
    packets = [p[:1] + b"\0" + p[2:] for p in Packetizer(*size).packets(picture(size))]
    assert feed(assembler, packets) == []
    assert assembler.malformed == len(packets)


@pytest.mark.parametrize("size", [size for size in SIZES if packet_count(*size) > 1])
def test_a_packet_overtaking_the_frame_before_it(size):
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    for number in range(0, 40, 2):  # from every place in the numbering
        one, two = sender.packets(picture(size, 1)), sender.packets(picture(size, 2))
        assert feed(assembler, two[:1] + one + two[1:], number / 60) == [
            picture(size, 1), picture(size, 2)]
    assert assembler.incomplete == 0


@pytest.mark.parametrize("fps", [100, 120])
def test_a_key_coming_round_again_is_not_a_repeat(fps):
    size = (128, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    for number in range(120):  # the same still picture every time
        packets = sender.packets(picture(size))
        assert feed(assembler, packets + packets[:3], number / fps) == [picture(size)]


def test_a_late_repeat_is_never_shown_again():
    size = (128, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    sent = [sender.packets(picture(size, n)) for n in range(8)]
    for number, packets in enumerate(sent):
        assert len(feed(assembler, packets, number / 120)) == 1
        for old in sent[:number + 1]:  # up to 7 frames late
            assert feed(assembler, old, number / 120) == []
    assert (assembler.complete, assembler.incomplete) == (8, 0)


@pytest.mark.parametrize("arrived", ["all", "all but the last", "only the last"])
@pytest.mark.parametrize("fps", [60, 120])
def test_a_long_loss_costs_nothing_more(fps, arrived):
    """Frame 15 has frame 0's key; neither its repeat nor its missing part."""
    size = (128, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    sent = [sender.packets(picture(size, n)) for n in range(17)]
    part = {"all": sent[0], "all but the last": sent[0][:-1],
            "only the last": sent[0][-1:]}[arrived]
    feed(assembler, part, 0.0)
    # One packet of the next is lost too: frame 0 must not fill it in.
    missing = 0 if arrived == "all but the last" else -1
    first = [p for p in sent[15] if p is not sent[15][missing]]
    assert feed(assembler, first, 15 / fps) == []
    assert feed(assembler, sent[16], 16 / fps) == [picture(size, 16)]
    assert assembler.incomplete == (1 if arrived == "all" else 2)


@pytest.mark.parametrize("lost", range(1, 15))
def test_an_old_frame_never_follows_a_newer_one(lost):
    size = (128, 64)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    sent = [sender.packets(picture(size, n)) for n in range(lost + 2)]
    newest = (lost + 1) / 120
    assert feed(assembler, sent[0][:-1], 0.0) == []
    assert feed(assembler, sent[-1], newest) == [picture(size, lost + 1)]
    assert feed(assembler, sent[0][-1:], newest + 1 / 120) == []


@pytest.mark.parametrize("stall,survives", [(0.05, True), (0.06, True), (0.095, True), (0.14, False)])
def test_a_stall_in_the_middle_of_a_frame(stall, survives):
    size = (192, 48)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    sent = [sender.packets(picture(size, n)) for n in range(3)]
    assert feed(assembler, sent[0], 0.0) and feed(assembler, sent[1][:9], 0.01) == []
    shown = feed(assembler, sent[1][9:], 0.01 + stall)
    assert shown == ([picture(size, 1)] if survives else [])
    assert feed(assembler, sent[2], 0.01 + stall) == [picture(size, 2)]
    if survives:
        assert (assembler.complete, assembler.incomplete) == (3, 0)


def test_an_expired_frame_is_counted_once():
    size = (192, 48)
    sender, assembler = Packetizer(*size), FrameAssembler(*size)
    first, second = sender.packets(picture(size, 1)), sender.packets(picture(size, 2))
    feed(assembler, first[:-1], 0.0)
    for number, raw in enumerate(second[:-1]):
        feed(assembler, [raw], 0.004 * number)
    feed(assembler, first[-1:], 0.08)  # after it was given up
    assert feed(assembler, second[-1:], 0.081) == [picture(size, 2)]
    assert (assembler.complete, assembler.incomplete) == (1, 1)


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

def simulate(arrivals, size=(64, 32), hz=120, until=None):
    """Play frames arriving at the given times on a panel refreshing at ``hz``.

    Returns (receiver, the refresh number each frame appeared at).
    """
    receiver = panel_receiver.Receiver("10.0.0.1", *size, refresh_hz=hz)
    sender = Packetizer(*size)
    pending = deque((at, sender.packets(picture(size, i % 5)))
                    for i, at in enumerate(sorted(arrivals)))
    until = until or pending[-1][0] + 1
    shown, now = [], 0.0
    while True:
        events = [at for at in (receiver.playout.due,
                                pending[0][0] if pending else None) if at is not None]
        now = max(now, min(events, default=until))
        if now >= until:
            return receiver, shown
        while pending and pending[0][0] <= now:
            at, packets = pending.popleft()
            for raw in packets:
                receiver.handle(raw, "10.0.0.1", at)
        if receiver.next_frame(now) is not None:
            shown.append(int(now * hz) + 1)  # a swap waits for the next refresh
            now = shown[-1] / hz + 1e-6
            receiver.playout.shown(now)


def test_only_the_server_is_listened_to():
    size = (64, 32)
    receiver = panel_receiver.Receiver("10.0.0.1", *size)
    for raw in Packetizer(*size).packets(picture(size)):
        receiver.handle(raw, "10.0.0.2", 0.0)
    assert receiver.assembler.complete == 0
    assert receiver.refused == packet_count(*size)
    assert "not from 10.0.0.1" in receiver.report()


@pytest.mark.parametrize("fps,hz", [(30, 120), (60, 120), (100, 100), (120, 120)])
def test_uneven_arrival_is_shown_evenly(fps, hz):
    rng = random.Random(fps)
    # The two clocks never agree exactly: this sender is 0.02% slow.
    arrivals = [i * 1.0002 / fps + rng.uniform(0, 0.01) for i in range(fps * 10)]
    receiver, shown = simulate(arrivals, hz=hz, until=9.9)
    assert receiver.assembler.incomplete == 0
    assert receiver.playout.late == receiver.playout.skipped == 0
    holds = [b - a for a, b in zip(shown[fps:], shown[fps + 1:])]
    uneven = [hold for hold in holds if hold != hz // fps]
    assert len(uneven) <= len(holds) * 0.01


def test_a_rate_that_does_not_divide_evenly_keeps_up():
    receiver, shown = simulate([i / 90 for i in range(900)], hz=120)
    assert receiver.playout.late == receiver.playout.skipped == 0
    assert len(shown) == 900


@pytest.mark.parametrize("fps", [60, 90, 120])
def test_a_stall_loses_nothing_that_arrives(fps):
    """After a stall many frames arrive at once; none is taken for a repeat."""
    arrivals = [max(i / fps, 3.12) if 3.0 <= i / fps else i / fps
                for i in range(fps * 6)]
    receiver, _ = simulate(arrivals, hz=120)
    assert receiver.assembler.complete == len(arrivals)
    assert receiver.playout.skipped <= fps * 0.12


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
    playout = receiver.playout
    assert len(playout.queue) <= playout.reserve + playout.reserve // 2 + 1


def test_a_still_picture_is_shown_at_once():
    receiver, shown = simulate([1.0, 2.0, 3.0, 4.0])
    assert [n / 120 for n in shown] == pytest.approx([1.08, 2.08, 3.08, 4.08], abs=0.02)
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


@pytest.mark.parametrize("lag", [1, 2])
@pytest.mark.parametrize("fps,hz,drawing", [
    (120, 120, 0), (60, 120, 0), (90, 120, 0), (50, 120, 0), (70, 100, 0), (30, 100, 0),
    (50, 100, 0.0072), (25, 100, 0.0072)])
def test_moving_pictures_are_corrected_for_scan_order(fps, hz, drawing, lag):
    """On every refresh the lower rows show what the upper did ``lag`` before,
    also when some frames stay up longer than others."""
    playout = panel_receiver.Playout(hz)
    order = panel_receiver.ScanOrder([(2, 4, lag)])
    on_panel, now = {}, 0.0  # refresh number -> (top, bottom)

    def show(image):
        nonlocal now
        now += drawing
        playout.drawn(now)
        number = int(now * hz + 1e-6) + 1
        on_panel[number] = (image.getpixel((0, 0))[0], image.getpixel((0, 3))[0])
        now = number / hz

    arrivals = deque(n / fps for n in range(200))
    while arrivals or playout.queue:
        while arrivals and arrivals[0] <= now + 1e-9:
            playout.push(200 - len(arrivals), arrivals.popleft())
        frame = playout.pop(now)
        if frame is None:
            now += 0.0002
            continue
        show_args = Image.new("RGB", (4, 4), (frame, 0, 0)), playout, order, show
        panel_receiver.show_frame(*show_args, clock=lambda: now)
    first, last = min(on_panel) + hz // 2, max(on_panel) - hz // 4
    seen = [on_panel.get(n) for n in range(first, last)]
    for index in range(1, len(seen)):
        seen[index] = seen[index] or seen[index - 1]  # stays up
    seen = [pair for pair in seen if pair]
    wrong = sum(low != top for (_, low), (top, _) in zip(seen[lag:], seen))
    assert wrong <= len(seen) * 0.03  # a correction of the reserve now and then


def test_the_lagging_half_catches_up_when_motion_stops():
    order = panel_receiver.ScanOrder([(2, 4, 1)])
    first, second, third = (Image.new("RGB", (4, 4), (n, 0, 0)) for n in (1, 2, 3))
    assert order.compose(first, 0.0, 0.01) is first and not order.lagging
    order.appeared(0.01)
    assert order.compose(second, 0.012, 0.01).getpixel((0, 3)) == (1, 0, 0)
    assert order.pause() is second
    assert order.pause() is None
    assert order.compose(third, 0.03, 0.01) is third  # nothing of the old one under it


def test_a_panel_needing_no_correction_gets_the_picture_as_it_is():
    order = panel_receiver.ScanOrder(None)
    for number in range(3):
        image = Image.new("RGB", (4, 4), (number, 0, 0))
        assert order.compose(image, number / 100, 0.01) is image
        assert not order.lagging
    assert order.pause() is None


def test_a_stream_with_no_complete_frame_is_still_reported():
    receiver = panel_receiver.Receiver("10.0.0.1", 128, 64)
    for raw in Packetizer(128, 32).packets(picture((128, 32))):
        receiver.handle(raw, "10.0.0.1", 1.0)
    assert not receiver.signal_lost(5.9)
    assert receiver.signal_lost(6.1)
    assert not receiver.signal_lost(20.0)
    assert "is the sender set to 128x64?" in receiver.report()


# --- the test pattern -----------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
def test_pattern_fits_every_size(size):
    pattern = stream_test.Pattern(*size)
    assert pattern.frame(0, 30).size == pattern.frame(100000, 30).size == size


def test_the_sender_stays_within_what_the_receiver_can_follow():
    assert stream_test.frame_rate("120") == 120
    for bad in ("121", "0", "nan"):
        with pytest.raises(argparse.ArgumentTypeError):
            stream_test.frame_rate(bad)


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


@pytest.mark.parametrize("drawing", [0.0005, 0.009, 0.015])
@pytest.mark.parametrize("fps", [25, 33, 30])
def test_a_slow_device_shows_every_frame_it_has_time_for(fps, drawing):
    """A Pi Zero W takes most of a refresh to draw one frame."""
    hz, now = 99.0, 0.0
    playout, order = panel_receiver.Playout(hz), panel_receiver.ScanOrder(None)

    def show(_image):
        nonlocal now
        now += drawing
        playout.drawn(now)
        now = (int(now * hz + 1e-6) + 1) / hz

    arrivals = deque(n / fps for n in range(fps * 20))
    shown = 0
    while arrivals or playout.queue:
        while arrivals and arrivals[0] <= now + 1e-9:
            playout.push(arrivals[0], arrivals.popleft())
        if playout.pop(now) is None:
            now += 0.0002
            continue
        shown += 1
        panel_receiver.show_frame(Image.new("RGB", (4, 4)), playout, order, show,
                                  clock=lambda: now)
    assert playout.skipped <= 3 and shown >= fps * 20 - 3
