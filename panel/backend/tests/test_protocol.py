import pytest

from acceso.protocol import (
    SOF, EOF_MARKER, CardRead, RfRead, ExitButton, InvalidFrame, PinRead,
    FrameParser, build_relay_command, checksum,
    InputState, InputConfig, build_input_config_command, build_input_config_query,
    MODE_BUTTON, MODE_SENSOR,
)


def frame(cmd, payload):
    return bytes([SOF, cmd, *payload, checksum(bytes([cmd, *payload])), EOF_MARKER])


def test_card_frame_from_protocol_doc():
    assert FrameParser().feed(bytes.fromhex("AA10000081FB6F0555")) == [CardRead(reader=0, code=8518511)]


def test_rf_and_exit_frames_from_protocol_doc():
    assert FrameParser().feed(bytes.fromhex("AA11A1234567B155") + bytes.fromhex("AA12011355")) == [RfRead(0xA1234567), ExitButton(1)]


def test_frame_split_across_reads():
    p = FrameParser(); data = bytes.fromhex("AA10000081FB6F0555")
    assert p.feed(data[:4]) == [] and p.feed(data[4:]) == [CardRead(0, 8518511)]


def test_garbage_and_unknown_command_are_skipped():   # riesgo 1
    assert FrameParser().feed(b"\x00\xff\xaa\x99" + b"\xaa" + frame(0x11, [0, 0, 0, 1])) == [RfRead(1)]


def test_bad_checksum_reported_then_parser_recovers():
    out = FrameParser().feed(bytes.fromhex("AA11A12345670055") + frame(0x12, [0]))
    assert isinstance(out[0], InvalidFrame) and out[0].reason == "checksum" and out[1] == ExitButton(0)


def test_out_of_range_ids_are_invalid():
    out = FrameParser().feed(frame(0x10, [7, 0, 0, 0, 1]) + frame(0x12, [2]))
    assert [o.reason for o in out] == ["lector 7 fuera de rango", "botón de salida 2 fuera de rango"]


def test_build_relay_command_matches_doc_and_validates():
    assert build_relay_command(1, 5000) == bytes.fromhex("AA20011388BA55")
    for bad in [(4, 1000), (-1, 1000), (0, 65536)]:
        with pytest.raises(ValueError):
            build_relay_command(*bad)


def test_truncated_frame_does_not_swallow_next_valid_frame():   # riesgo 1
    out = FrameParser().feed(bytes.fromhex("AA100000") + frame(0x11, [0, 0, 0, 1]))
    assert len(out) == 2
    assert out[0].reason == "eof" and out[1] == RfRead(1)


def test_pin_frame_from_protocol_doc():
    assert FrameParser().feed(bytes.fromhex("AA1300060102030405061255")) == [PinRead(reader=0, pin="123456")]


def test_pin_with_leading_zero_and_padding():
    assert FrameParser().feed(frame(0x13, [3, 4, 0, 1, 2, 3, 0, 0])) == [PinRead(3, "0123")]


@pytest.mark.parametrize("payload", [
    [0, 0, 0, 0, 0, 0, 0, 0],      # longitud 0
    [0, 4, 1, 2, 10, 4, 0, 0],     # dígito 10
    [4, 4, 1, 2, 3, 4, 0, 0],      # lector 4
    [0, 4, 1, 2, 3, 4, 0, 5],      # relleno distinto de cero
])
def test_invalid_pin_frames(payload):
    out = FrameParser().feed(frame(0x13, payload) + frame(0x12, [0]))
    assert isinstance(out[0], InvalidFrame)
    assert out[-1] == ExitButton(0)


def test_invalid_pin_length_7_is_invalid_frame_and_parser_recovers():
    out = FrameParser().feed(frame(0x13, [0, 7, 1, 2, 3, 4, 5, 6]) + frame(0x12, [1]))
    assert isinstance(out[0], InvalidFrame) and out[0].reason != "checksum"
    assert out[1] == ExitButton(1)


def test_pin_frame_split_across_reads():
    p = FrameParser(); data = bytes.fromhex("AA1300060102030405061255")
    assert p.feed(data[:5]) == [] and p.feed(data[5:]) == [PinRead(0, "123456")]


def test_input_state_frame():
    assert FrameParser().feed(bytes.fromhex("AA140101145 5".replace(" ", ""))) == [InputState(1, True)]
    assert FrameParser().feed(frame(0x14, [0, 0])) == [InputState(0, False)]


def test_input_state_out_of_range_is_invalid():
    for payload in ([2, 0], [0, 2]):
        (r,) = FrameParser().feed(frame(0x14, payload))
        assert isinstance(r, InvalidFrame)


def test_input_config_frame():
    assert FrameParser().feed(frame(0x22, [0, 1, 2, 0x0B, 0xB8, 0x00, 0xC8])) == [
        InputConfig(0, MODE_SENSOR, 2, 3000, 200)]


@pytest.mark.parametrize("payload", [
    [2, 0, 0, 0x0B, 0xB8, 0, 0x32],      # entrada
    [0, 2, 0, 0x0B, 0xB8, 0, 0x32],      # modo
    [0, 0, 4, 0x0B, 0xB8, 0, 0x32],      # salida
    [0, 0, 0, 0x00, 0x63, 0, 0x32],      # duración baja
    [0, 0, 0, 0xFD, 0xE9, 0, 0x32],      # duración alta (65001)
    [0, 0, 0, 0x0B, 0xB8, 0, 0x13],      # antirrebote bajo
    [0, 0, 0, 0x0B, 0xB8, 0x07, 0xD1],   # antirrebote alto (2001)
])
def test_input_config_out_of_range_is_invalid(payload):
    (r,) = FrameParser().feed(frame(0x22, payload))
    assert isinstance(r, InvalidFrame)


def test_input_frames_bad_checksum_are_invalid():
    good = bytearray(frame(0x22, [0, 1, 2, 0x0B, 0xB8, 0, 0xC8]))
    good[-2] ^= 0xFF
    (r,) = FrameParser().feed(bytes(good))
    assert isinstance(r, InvalidFrame) and r.reason == "checksum"
    st = bytearray(frame(0x14, [1, 1]))
    st[-2] ^= 0xFF
    (r,) = FrameParser().feed(bytes(st))
    assert isinstance(r, InvalidFrame)


def test_build_input_config_command():
    body = bytes([0x21, 1, 0, 1, 0x13, 0x88, 0x00, 0x32])
    assert build_input_config_command(InputConfig(1, 0, 1, 5000, 50)) == bytes(
        [0xAA, 0x21, 1, 0, 1, 0x13, 0x88, 0x00, 0x32, checksum(body), 0x55])


def test_build_input_config_query():
    assert build_input_config_query(0) == bytes([0xAA, 0x23, 0, 0x23, 0x55])


@pytest.mark.parametrize("cfg", [
    InputConfig(2, 0, 0, 3000, 50), InputConfig(0, 2, 0, 3000, 50), InputConfig(0, 0, 4, 3000, 50),
    InputConfig(0, 0, 0, 99, 50), InputConfig(0, 0, 0, 65001, 50),
    InputConfig(0, 0, 0, 3000, 19), InputConfig(0, 0, 0, 3000, 2001),
])
def test_build_input_config_command_rejects_out_of_range(cfg):
    with pytest.raises(ValueError):
        build_input_config_command(cfg)


def test_build_input_config_query_rejects_bad_input():
    with pytest.raises(ValueError):
        build_input_config_query(2)
