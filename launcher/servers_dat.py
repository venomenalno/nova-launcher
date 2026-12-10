"""Minimal, lossless Minecraft ``servers.dat`` (uncompressed NBT) helper.

Reads existing ``servers.dat`` files in big-endian NBT format, preserves all
existing server entries and their extra tags (``icon``, ``acceptTextures``,
``hidden``, etc.), and ensures ``127.0.0.1:25565`` is present so the host can
also see their local server in the Minecraft multiplayer list.
"""

from __future__ import annotations

import logging
import os
import struct
from pathlib import Path
from typing import Any

logger = logging.getLogger("nova.servers_dat")

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class _NbtReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def read(self, fmt: str) -> Any:
        size = struct.calcsize(fmt)
        if self.pos + size > len(self.data):
            raise ValueError("Unexpected end of NBT data")
        values = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += size
        return values[0] if len(values) == 1 else values

    def read_bytes(self, length: int) -> bytes:
        if length < 0 or self.pos + length > len(self.data):
            raise ValueError("Invalid NBT byte length")
        chunk = self.data[self.pos : self.pos + length]
        self.pos += length
        return chunk

    def read_string(self) -> str:
        length = self.read(">H")
        return self.read_bytes(length).decode("utf-8", errors="replace")

    def read_tag_payload(self, tag_type: int) -> tuple[int, Any]:
        if tag_type == TAG_BYTE:
            return (TAG_BYTE, self.read(">b"))
        if tag_type == TAG_SHORT:
            return (TAG_SHORT, self.read(">h"))
        if tag_type == TAG_INT:
            return (TAG_INT, self.read(">i"))
        if tag_type == TAG_LONG:
            return (TAG_LONG, self.read(">q"))
        if tag_type == TAG_FLOAT:
            return (TAG_FLOAT, self.read(">f"))
        if tag_type == TAG_DOUBLE:
            return (TAG_DOUBLE, self.read(">d"))
        if tag_type == TAG_BYTE_ARRAY:
            length = self.read(">i")
            return (TAG_BYTE_ARRAY, self.read_bytes(length))
        if tag_type == TAG_STRING:
            return (TAG_STRING, self.read_string())
        if tag_type == TAG_LIST:
            elem_type = self.read(">B")
            count = self.read(">i")
            if count < 0:
                raise ValueError("Negative NBT list count")
            items = [self.read_tag_payload(elem_type)[1] for _ in range(count)]
            return (TAG_LIST, (elem_type, items))
        if tag_type == TAG_COMPOUND:
            entries: list[tuple[str, int, Any]] = []
            while True:
                sub_type = self.read(">B")
                if sub_type == TAG_END:
                    break
                name = self.read_string()
                _, value = self.read_tag_payload(sub_type)
                entries.append((name, sub_type, value))
            return (TAG_COMPOUND, entries)
        if tag_type == TAG_INT_ARRAY:
            count = self.read(">i")
            if count < 0:
                raise ValueError("Negative NBT int array count")
            return (TAG_INT_ARRAY, [self.read(">i") for _ in range(count)])
        if tag_type == TAG_LONG_ARRAY:
            count = self.read(">i")
            if count < 0:
                raise ValueError("Negative NBT long array count")
            return (TAG_LONG_ARRAY, [self.read(">q") for _ in range(count)])
        raise ValueError(f"Unknown NBT tag type: {tag_type}")


def _write_string(out: bytearray, text: str) -> None:
    raw = text.encode("utf-8")
    out.extend(struct.pack(">H", len(raw)))
    out.extend(raw)


def _write_payload(out: bytearray, tag_type: int, value: Any) -> None:
    if tag_type == TAG_BYTE:
        out.extend(struct.pack(">b", int(value)))
    elif tag_type == TAG_SHORT:
        out.extend(struct.pack(">h", int(value)))
    elif tag_type == TAG_INT:
        out.extend(struct.pack(">i", int(value)))
    elif tag_type == TAG_LONG:
        out.extend(struct.pack(">q", int(value)))
    elif tag_type == TAG_FLOAT:
        out.extend(struct.pack(">f", float(value)))
    elif tag_type == TAG_DOUBLE:
        out.extend(struct.pack(">d", float(value)))
    elif tag_type == TAG_BYTE_ARRAY:
        raw = bytes(value)
        out.extend(struct.pack(">i", len(raw)))
        out.extend(raw)
    elif tag_type == TAG_STRING:
        _write_string(out, str(value))
    elif tag_type == TAG_LIST:
        elem_type, items = value
        out.extend(struct.pack(">Bi", int(elem_type), len(items)))
        for item in items:
            _write_payload(out, elem_type, item)
    elif tag_type == TAG_COMPOUND:
        for name, sub_type, sub_val in value:
            out.extend(struct.pack(">B", int(sub_type)))
            _write_string(out, name)
            _write_payload(out, sub_type, sub_val)
        out.extend(struct.pack(">B", TAG_END))
    elif tag_type == TAG_INT_ARRAY:
        out.extend(struct.pack(">i", len(value)))
        for item in value:
            out.extend(struct.pack(">i", int(item)))
    elif tag_type == TAG_LONG_ARRAY:
        out.extend(struct.pack(">i", len(value)))
        for item in value:
            out.extend(struct.pack(">q", int(item)))
    else:
        raise ValueError(f"Unsupported NBT tag type: {tag_type}")


def _compound_get(entries: list[tuple[str, int, Any]], key: str) -> Any:
    for name, _, value in entries:
        if name == key:
            return value
    return None


def ensure_local_server_entry(
    game_dir: Path,
    ip: str = "127.0.0.1:25565",
    name: str = "Мой локальный сервер",
) -> bool:
    """Ensure ``ip`` is present in ``<game_dir>/servers.dat``.

    Returns True if the file was created or updated, False if already present
    or if an existing file could not be parsed safely.
    """
    game_dir.mkdir(parents=True, exist_ok=True)
    path = game_dir / "servers.dat"
    root_name = ""
    root_entries: list[tuple[str, int, Any]] = []

    if path.is_file():
        try:
            raw = path.read_bytes()
            reader = _NbtReader(raw)
            root_type = reader.read(">B")
            if root_type != TAG_COMPOUND:
                raise ValueError(f"Expected root TAG_Compound, got {root_type}")
            root_name = reader.read_string()
            _, root_entries = reader.read_tag_payload(TAG_COMPOUND)
        except Exception as exc:
            logger.warning("Не удалось прочитать servers.dat (%s); файл не изменён", exc)
            return False

    servers_idx = -1
    elem_type = TAG_COMPOUND
    server_list: list[list[tuple[str, int, Any]]] = []
    for idx, (entry_name, entry_type, entry_value) in enumerate(root_entries):
        if entry_name == "servers" and entry_type == TAG_LIST:
            servers_idx = idx
            elem_type, existing_items = entry_value
            if elem_type != TAG_COMPOUND:
                logger.warning("Неожиданный тип списка в servers.dat; файл не изменён")
                return False
            server_list = list(existing_items)
            break

    normalized_target = ip.strip().lower()
    accepted = {normalized_target}
    if normalized_target == "127.0.0.1:25565":
        accepted.update({"127.0.0.1", "localhost", "localhost:25565"})

    for item in server_list:
        existing_ip = str(_compound_get(item, "ip") or "").strip().lower()
        if existing_ip in accepted:
            return False

    new_entry: list[tuple[str, int, Any]] = [
        ("name", TAG_STRING, name),
        ("ip", TAG_STRING, ip),
    ]
    server_list.insert(0, new_entry)

    if servers_idx >= 0:
        root_entries[servers_idx] = ("servers", TAG_LIST, (TAG_COMPOUND, server_list))
    else:
        root_entries.append(("servers", TAG_LIST, (TAG_COMPOUND, server_list)))

    out = bytearray()
    out.extend(struct.pack(">B", TAG_COMPOUND))
    _write_string(out, root_name)
    _write_payload(out, TAG_COMPOUND, root_entries)

    tmp = path.with_suffix(".dat.tmp")
    try:
        tmp.write_bytes(bytes(out))
        os.replace(tmp, path)
        logger.info("Добавлен локальный сервер %s в %s", ip, path)
        return True
    except OSError as exc:
        logger.warning("Не удалось записать servers.dat: %s", exc)
        tmp.unlink(missing_ok=True)
        return False
