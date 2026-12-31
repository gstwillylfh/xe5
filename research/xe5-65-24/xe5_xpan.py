#!/usr/bin/env python3
"""Build the checked RAM-word patch that enables 65:24 on X-E5 1.12."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path


STREAM_BASE = 0x011C1000
STREAM_SHA256 = "eb627807dbca12cb156a5cbcb049277e1a93632f120a930a6a549a5ba7e331e2"
PATCH_MAGIC = b"FMPL"
PATCH_HEADER_SIZE = 16
PATCH_RECORD_SIZE = 12
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BINDING_ABI = 1
BINDING_WORDS = 54
FIRMWARE_ID_BYTES = 32
BOARD_HEADER_BYTES = 16
BOARD_OPERATION_BYTES = 24
BOARD_OPERATIONS = 48
STAGING_ALIGNMENT = 0x100_0000


@dataclass(frozen=True)
class WordEdit:
    address: int
    old: int
    new: int
    name: str


AVAILABILITY_EDITS = tuple(
    WordEdit(address, 0, 1, f"still mode {mode} allows 65:24")
    for mode, address in enumerate(
        range(0x017573E8, 0x01757404, 4),
        start=1,
    )
)

DIMENSION_EDITS = (
    WordEdit(0x01A2AF00, 0, 7728, "L width"),
    WordEdit(0x01A2AF04, 0, 2856, "L height"),
    WordEdit(0x01A2AF70, 0, 5472, "M width"),
    WordEdit(0x01A2AF74, 0, 2024, "M height"),
    WordEdit(0x01A2AE90, 0, 3888, "S width"),
    WordEdit(0x01A2AE94, 0, 1432, "S height"),
)

EDITS = AVAILABILITY_EDITS + DIMENSION_EDITS


def word(stream: bytes, address: int) -> int:
    offset = address - STREAM_BASE
    if offset < 0 or offset + 4 > len(stream):
        raise ValueError(f"stream does not contain word at {address:#x}")
    return struct.unpack_from("<I", stream, offset)[0]


def verify_stream(stream: bytes) -> None:
    digest = hashlib.sha256(stream).hexdigest()
    if digest != STREAM_SHA256:
        raise ValueError(
            "camera-app stream SHA-256 differs from X-E5 1.12: "
            f"expected {STREAM_SHA256}, got {digest}"
        )
    for edit in EDITS:
        held = word(stream, edit.address)
        if held != edit.old:
            raise ValueError(
                f"{edit.name} at {edit.address:#x} holds {held:#010x}, "
                f"expected stock {edit.old:#010x}"
            )


def encode_patch(edits: tuple[WordEdit, ...] = EDITS) -> bytes:
    records = b"".join(
        struct.pack("<III", edit.address, edit.old, edit.new) for edit in edits
    )
    return struct.pack("<4sIII", PATCH_MAGIC, len(edits), zlib.crc32(records), 0) + records


def build_patch(stream: bytes, *, check_stream: bool = True) -> bytes:
    if check_stream:
        verify_stream(stream)
    else:
        for edit in EDITS:
            held = word(stream, edit.address)
            if held != edit.old:
                raise ValueError(
                    f"{edit.name} at {edit.address:#x} holds {held:#010x}, "
                    f"expected stock {edit.old:#010x}"
                )
    return encode_patch()


def decode_patch(data: bytes) -> tuple[WordEdit, ...]:
    if len(data) < PATCH_HEADER_SIZE:
        raise ValueError("patch is shorter than its header")
    magic, count, checksum, _status = struct.unpack_from("<4sIII", data)
    expected_size = PATCH_HEADER_SIZE + count * PATCH_RECORD_SIZE
    if magic != PATCH_MAGIC:
        raise ValueError(f"patch magic is {magic!r}, expected {PATCH_MAGIC!r}")
    if count == 0:
        raise ValueError("patch contains no word edits")
    if len(data) != expected_size:
        raise ValueError(f"patch size is {len(data)}, expected {expected_size}")
    records = data[PATCH_HEADER_SIZE:]
    if zlib.crc32(records) != checksum:
        raise ValueError("patch CRC-32 does not match its records")
    decoded = []
    for index in range(count):
        address, old, new = struct.unpack_from(
            "<III", records, index * PATCH_RECORD_SIZE
        )
        decoded.append(WordEdit(address, old, new, f"record {index}"))
    return tuple(decoded)


def verify_patch(data: bytes) -> None:
    actual = decode_patch(data)
    expected = tuple((edit.address, edit.old, edit.new) for edit in EDITS)
    held = tuple((edit.address, edit.old, edit.new) for edit in actual)
    if held != expected:
        raise ValueError("patch words differ from the X-E5 65:24 patch")


def align_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def branch(at: int, target: int, link: bool = False) -> int:
    delta = target - at
    if delta % 4 != 0 or not -(1 << 27) <= delta < (1 << 27):
        raise ValueError(f"AArch64 branch from {at:#x} to {target:#x} is out of range")
    opcode = 0x94000000 if link else 0x14000000
    return opcode | (((delta >> 2) & 0x03FFFFFF))


def put_word(data: bytearray, at: int, value: int) -> None:
    struct.pack_into("<I", data, at, value)


def put_qword(data: bytearray, at: int, value: int) -> None:
    struct.pack_into("<Q", data, at, value)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_loader(repository_root: Path = REPOSITORY_ROOT) -> bytes:
    facts = load_json(
        repository_root
        / "catalog"
        / "firmware"
        / "xe5"
        / "1.12"
        / "sd-boot-v2.generated.json"
    )
    recipes = json.loads(
        (
            repository_root / "catalog" / "recovery" / "recipes.generated.json"
        ).read_text(encoding="utf-8")
    )
    recipe = next(row for row in recipes if row["firmware_id"] == "xe5-112")
    setup = recipe["xp5"]
    assets = repository_root / "crates" / "recovery" / "assets"
    layout = load_json(
        assets / "sd-boot-v2-xp5-xe5-loader.generated.json"
    )
    program = bytearray(
        (assets / "sd-boot-v2-xp5-xe5-loader.generated.bin").read_bytes()
    )

    if facts["schema"] != 1 or facts["firmware_id"] != "xe5-112":
        raise ValueError("X-E5 SD-boot-v2 facts differ")
    if facts["update_sha256"] != recipe["source_sha256"]:
        raise ValueError("X-E5 recipe and SD-boot-v2 facts name another update")
    if layout["schema"] != 1 or layout["image_bytes"] != len(program):
        raise ValueError("X-E5 loader layout differs")

    setup_at = setup["base"]
    initializer_call = (
        setup_at + setup["bootstrap_offset"] - 0x800 + 36
    )
    if (
        setup_at != facts["setup"]["load_address"]
        or setup["low_length"] != facts["setup"]["size"]
        or setup["reset_copy_size"] != facts["reset_stage"]["size"]
        or facts["initializer_call"]["address"] != initializer_call
        or branch(
            initializer_call,
            setup["initializer"]["address"],
            link=True,
        )
        != facts["initializer_call"]["word"]
    ):
        raise ValueError("X-E5 loader facts differ from the recovery recipe")

    copied_end = setup_at + facts["setup"]["size"]
    window_start = align_up(max(copied_end, setup["stack"] + 0x100), 0x1000)
    window_end = setup_at + 0x38800
    if window_start + len(program) > window_end:
        raise ValueError("X-E5 loader exceeds its SRAM workspace")

    board = setup["board"]
    operations = board["operations"]
    if (
        board["timeout_setting"] > 14
        or len(operations) > BOARD_OPERATIONS
        or setup.get("stock_selector") is not None
    ):
        raise ValueError("X-E5 SD board binding differs")
    board_at = layout["symbols"]["setup_sd_board"]
    board_bytes = BOARD_HEADER_BYTES + BOARD_OPERATIONS * BOARD_OPERATION_BYTES
    if any(program[board_at : board_at + board_bytes]):
        raise ValueError("X-E5 board binding template changed")
    put_qword(program, board_at, board["host"])
    put_word(program, board_at + 8, board["timeout_setting"])
    put_word(program, board_at + 12, len(operations))
    for index, operation in enumerate(operations):
        at = board_at + BOARD_HEADER_BYTES + index * BOARD_OPERATION_BYTES
        put_qword(program, at, operation["address"])
        put_word(program, at + 8, operation["mask"])
        put_word(program, at + 12, operation["value"])
        put_word(program, at + 16, operation["kind"])

    section_end = max(
        section["address"] + section["size"] for section in facts["sections"]
    )
    section_end = max(
        section_end,
        facts["reset_stage"]["load_address"] + facts["reset_stage"]["size"],
        facts["resident_region"]["address"] + facts["resident_region"]["size"],
    )
    staging_address = align_up(section_end, STAGING_ALIGNMENT)
    staging_size = align_up(2 * facts["resident_region"]["size"] + 0x1000, STAGING_ALIGNMENT)

    flash = setup["flash"]
    lamp = setup["lamp"]
    load = facts["section4_load"]
    section = facts["section4"]
    pins = []
    for pin in flash["pins"]:
        pins.extend((pin["address"], pin["value"]))
    binding = [
        BINDING_ABI,
        flash["controller"],
        flash["aperture"],
        flash["window_mask"],
        flash["clock"],
        flash["clock_commit"],
        1_000_000,
        *pins,
        lamp["pio_base"],
        lamp["clock_address"],
        lamp["clock_mask"],
        lamp["reset_address"],
        lamp["reset_mask"],
        lamp["green_port"],
        lamp["red_port"],
        lamp["pin"],
        setup_at + 0x3A800,
        facts["header"]["crc32"],
        facts["setup"]["flash_offset"],
        setup_at,
        facts["setup"]["size"],
        facts["setup"]["crc32"],
        window_start,
        facts["initializer_call"]["address"],
        facts["initializer_call"]["word"],
        setup["initializer"]["address"],
        setup["delay"]["address"],
        facts["reset_stage"]["load_address"],
        facts["reset_stage"]["size"],
        facts["reset_stage"]["crc32"],
        load["call_site"],
        load["call_word"],
        load["decode"],
        load["padding"]["address"],
        load["padding"]["size"],
        section["load_address"],
        section["size"],
        facts["resident_region"]["address"],
        facts["resident_region"]["size"],
        staging_address,
        staging_size,
        1_000_000,
        500,
    ]
    if len(binding) != BINDING_WORDS:
        raise ValueError(
            f"X-E5 loader binding has {len(binding)} fields, expected {BINDING_WORDS}"
        )
    firmware_id = facts["firmware_id"].encode("ascii")
    if len(firmware_id) >= FIRMWARE_ID_BYTES:
        raise ValueError("X-E5 firmware id is too long for the loader")
    binding_bytes = b"".join(
        struct.pack("<Q", value) for value in binding
    )
    binding_bytes += firmware_id.ljust(FIRMWARE_ID_BYTES, b"\0")
    binding_at = layout["symbols"]["sdb2_binding"]
    template = program[binding_at : binding_at + len(binding_bytes)]
    if template[:8] != BINDING_ABI.to_bytes(8, "little") or any(template[8:]):
        raise ValueError("X-E5 loader binding template changed")
    program[binding_at : binding_at + len(binding_bytes)] = binding_bytes

    offset = window_start - setup_at
    output = bytearray(offset + len(program))
    put_word(output, 0, branch(setup_at, window_start))
    output[offset:] = program
    return bytes(output)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build or verify the X-E5 1.12 65:24 SD-boot patch."
    )
    command = parser.add_subparsers(dest="command", required=True)

    build = command.add_parser("build", help="build FUJIMOD.BIN")
    build.add_argument("stream", type=Path, help="unpacked X-E5 camera-app stream")
    build.add_argument("output", type=Path, help="output FUJIMOD.BIN path")

    loader = command.add_parser(
        "loader", help="build the X-E5 SD-boot-v2 marble_init.bin"
    )
    loader.add_argument("output", type=Path, help="output marble_init.bin path")

    card = command.add_parser("card", help="build both X-E5 SD-card files")
    card.add_argument("stream", type=Path, help="unpacked X-E5 camera-app stream")
    card.add_argument("output", type=Path, help="output directory")

    verify = command.add_parser("verify", help="verify a FUJIMOD.BIN")
    verify.add_argument("patch", type=Path, help="patch file to verify")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "build":
        patch = build_patch(args.stream.read_bytes())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(patch)
        print(
            f"wrote {args.output} ({len(patch)} bytes, "
            f"{len(EDITS)} checked word edits)"
        )
        return
    if args.command == "loader":
        loader = build_loader()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(loader)
        print(
            f"wrote {args.output} ({len(loader)} bytes, "
            f"sha256={hashlib.sha256(loader).hexdigest()})"
        )
        return
    if args.command == "card":
        args.output.mkdir(parents=True, exist_ok=True)
        patch = build_patch(args.stream.read_bytes())
        loader = build_loader()
        (args.output / "FUJIMOD.BIN").write_bytes(patch)
        (args.output / "marble_init.bin").write_bytes(loader)
        print(
            f"wrote {args.output}: FUJIMOD.BIN={len(patch)} bytes, "
            f"marble_init.bin={len(loader)} bytes"
        )
        return

    verify_patch(args.patch.read_bytes())
    print(
        f"verified {args.patch}: X-E5 1.12 65:24, "
        f"{len(EDITS)} checked word edits"
    )


if __name__ == "__main__":
    main()
