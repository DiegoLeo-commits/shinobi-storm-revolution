#!/usr/bin/env python3
"""Safe CRILAYLA decompressor (port of cmp_cri.c, with bounds checks).

The C extension crashes on malformed streams found by false-positive magic
scans; this version raises ValueError instead.
"""

from __future__ import annotations

import struct

VLE_LENS = (2, 3, 5, 8)


def decompress(data: bytes) -> bytes:
    if data[:8] != b"CRILAYLA":
        raise ValueError("not CRILAYLA")
    uncompressed_size = struct.unpack_from("<I", data, 8)[0]
    header_offset = struct.unpack_from("<I", data, 12)[0] + 0x10
    if uncompressed_size <= 0 or uncompressed_size > (1 << 26):
        raise ValueError("implausible uncompressed size")
    if header_offset + 0x100 > len(data):
        raise ValueError("literal header out of range")
    if len(data) < 0x100 + 0x10:
        raise ValueError("truncated stream")

    out = bytearray(uncompressed_size + 0x100)
    out[:0x100] = data[header_offset:header_offset + 0x100]
    input_offset = len(data) - 0x100 - 1
    output_end = 0x100 + uncompressed_size - 1
    bit_pool = 0
    bits_left = 0
    bytes_out = 0

    def get_bits(count: int) -> int:
        nonlocal input_offset, bit_pool, bits_left
        value = 0
        produced = 0
        while produced < count:
            if bits_left == 0:
                if input_offset < 0:
                    raise ValueError("input exhausted")
                bit_pool = data[input_offset]
                bits_left = 8
                input_offset -= 1
            this_round = min(bits_left, count - produced)
            value = (value << this_round) | (
                (bit_pool >> (bits_left - this_round)) & ((1 << this_round) - 1)
            )
            bits_left -= this_round
            produced += this_round
        return value

    while bytes_out < uncompressed_size:
        if get_bits(1):
            backref = output_end - bytes_out + get_bits(13) + 3
            length = 3
            for width in VLE_LENS:
                level = get_bits(width)
                length += level
                if level != (1 << width) - 1:
                    break
            else:
                while True:
                    level = get_bits(8)
                    length += level
                    if level != 255:
                        break
            if length < 0 or length > uncompressed_size - bytes_out:
                raise ValueError("bad backreference length")
            if backref < 0 or backref > output_end:
                raise ValueError("bad backreference offset")
            for _ in range(length):
                out[output_end - bytes_out] = out[backref]
                bytes_out += 1
                backref -= 1
        else:
            out[output_end - bytes_out] = get_bits(8)
            bytes_out += 1
    return bytes(out)
