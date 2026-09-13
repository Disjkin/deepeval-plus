from __future__ import annotations

import hashlib
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from openpyxl.utils import get_column_letter

from ..domain.models import CaseAttachment, new_id


REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF


@dataclass
class EmbeddedPayload:
    row: int
    column: int
    filename: str
    data: bytes
    source_path: str


def extract_case_attachments(
    workbook_path: str | Path,
    *,
    sheet_name: str,
    file_column: int,
    dataset_id: str,
    attachment_dir: str | Path,
) -> dict[int, list[CaseAttachment]]:
    """Extract embedded files anchored in the given file column and group them by row."""
    workbook_path = Path(workbook_path)
    attachment_root = Path(attachment_dir) / dataset_id
    attachment_root.mkdir(parents=True, exist_ok=True)
    grouped: dict[int, list[CaseAttachment]] = {}
    with zipfile.ZipFile(workbook_path) as archive:
        sheet_path = _sheet_path_for_name(archive, sheet_name)
        relationships = _relationships(archive, _rels_path(sheet_path))
        drawing_paths = [
            _resolve_target(sheet_path, rel["target"])
            for rel in relationships.values()
            if "drawing" in rel["type"].lower()
        ]
        for drawing_path in drawing_paths:
            for payload in _payloads_from_drawing(archive, drawing_path):
                if payload.column != file_column:
                    continue
                attachment = _store_payload(
                    payload,
                    attachment_root=attachment_root,
                    sheet_name=sheet_name,
                    dataset_id=dataset_id,
                )
                grouped.setdefault(payload.row, []).append(attachment)
    return grouped


def _sheet_path_for_name(archive: zipfile.ZipFile, sheet_name: str) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    workbook_rels = _relationships(archive, "xl/_rels/workbook.xml.rels")
    for sheet in workbook.findall(".//{*}sheet"):
        if sheet.attrib.get("name") != sheet_name:
            continue
        rel_id = sheet.attrib.get(f"{REL_NS}id")
        if not rel_id or rel_id not in workbook_rels:
            break
        return _resolve_target("xl/workbook.xml", workbook_rels[rel_id]["target"])
    raise ValueError(f"无法定位工作表 XML: {sheet_name}")


def _relationships(archive: zipfile.ZipFile, path: str) -> dict[str, dict[str, str]]:
    if path not in archive.namelist():
        return {}
    root = ET.fromstring(archive.read(path))
    result: dict[str, dict[str, str]] = {}
    for rel in root:
        rel_id = rel.attrib.get("Id")
        if rel_id:
            result[rel_id] = {
                "target": rel.attrib.get("Target", ""),
                "type": rel.attrib.get("Type", ""),
            }
    return result


def _rels_path(part_path: str) -> str:
    path = PurePosixPath(part_path)
    return str(path.parent / "_rels" / f"{path.name}.rels")


def _resolve_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base = PurePosixPath(source_part).parent
    resolved = base / target
    parts: list[str] = []
    for part in resolved.parts:
        if part in {"", "."}:
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def _payloads_from_drawing(archive: zipfile.ZipFile, drawing_path: str) -> list[EmbeddedPayload]:
    if drawing_path not in archive.namelist():
        return []
    rels = _relationships(archive, _rels_path(drawing_path))
    root = ET.fromstring(archive.read(drawing_path))
    payloads: list[EmbeddedPayload] = []
    for anchor in [node for node in root.iter() if node.tag.endswith("Anchor")]:
        from_node = next((child for child in anchor if child.tag.endswith("from")), None)
        if from_node is None:
            continue
        row = _child_int(from_node, "row") + 1
        column = _child_int(from_node, "col") + 1
        for rel_id in _relationship_ids(anchor):
            relationship = rels.get(rel_id)
            if not relationship:
                continue
            target_path = _resolve_target(drawing_path, relationship["target"])
            if target_path not in archive.namelist():
                continue
            raw = archive.read(target_path)
            filename, data = _embedded_file_from_bytes(raw, fallback_name=Path(target_path).name)
            payloads.append(EmbeddedPayload(row=row, column=column, filename=filename, data=data, source_path=target_path))
    return payloads


def _child_int(node: ET.Element, local_name: str) -> int:
    child = next((value for value in node if value.tag.endswith(local_name)), None)
    if child is None or child.text is None:
        return 0
    try:
        return int(child.text)
    except ValueError:
        return 0


def _relationship_ids(node: ET.Element) -> list[str]:
    values: list[str] = []
    for element in node.iter():
        for key, value in element.attrib.items():
            if key.endswith("}id") or key in {"r:id", "id"}:
                if value.startswith("rId") and value not in values:
                    values.append(value)
    return values


def _store_payload(
    payload: EmbeddedPayload,
    *,
    attachment_root: Path,
    sheet_name: str,
    dataset_id: str,
) -> CaseAttachment:
    content_hash = hashlib.sha256(payload.data).hexdigest()
    safe_name = _safe_filename(payload.filename)
    file_id = new_id("attachment")
    storage_path = attachment_root / f"{file_id}_{safe_name}"
    storage_path.write_bytes(payload.data)
    return CaseAttachment(
        id=file_id,
        filename=payload.filename,
        extension=Path(payload.filename).suffix.lower(),
        content_hash=content_hash,
        size_bytes=len(payload.data),
        storage_path=str(storage_path),
        source_sheet=sheet_name,
        source_row=payload.row,
        source_column=payload.column,
        anchor_cell=f"{get_column_letter(payload.column)}{payload.row}",
    )


def _safe_filename(value: str) -> str:
    name = Path(value or "embedded.bin").name
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "embedded.bin"


def _embedded_file_from_bytes(raw: bytes, *, fallback_name: str) -> tuple[str, bytes]:
    direct = _direct_file(raw, fallback_name)
    if direct is not None:
        return direct
    native = _ole10_native(raw)
    if native is not None:
        return native
    return fallback_name, raw


def _direct_file(raw: bytes, fallback_name: str) -> tuple[str, bytes] | None:
    ext = _extension_from_magic(raw)
    if not ext:
        return None
    name = fallback_name
    if not Path(name).suffix:
        name = f"{name}{ext}"
    return name, raw


def _extension_from_magic(data: bytes) -> str | None:
    if data.startswith(b"%PDF"):
        return ".pdf"
    if data.startswith(b"PK\x03\x04"):
        return ".zip"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    return None


def _ole10_native(raw: bytes) -> tuple[str, bytes] | None:
    if not raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return None
    try:
        cfb = _CompoundFile(raw)
        stream = cfb.stream_containing("Ole10Native")
    except (KeyError, ValueError, struct.error):
        return None
    if not stream:
        return None
    payload = _payload_from_native_stream(stream)
    if payload is None:
        return None
    filename, data = payload
    ext = _extension_from_magic(data)
    if ext and not Path(filename).suffix:
        filename = f"{filename}{ext}"
    return filename, data


def _payload_from_native_stream(stream: bytes) -> tuple[str, bytes] | None:
    magic_positions = [
        index
        for marker in (b"%PDF", b"PK\x03\x04", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")
        if (index := stream.find(marker)) >= 0
    ]
    if not magic_positions:
        return None
    start = min(magic_positions)
    filename = _best_name_from_native_header(stream[:start]) or "embedded"
    return filename, stream[start:]


def _best_name_from_native_header(header: bytes) -> str | None:
    chunks = [chunk for chunk in header.split(b"\x00") if 1 <= len(chunk) <= 260]
    decoded: list[str] = []
    for chunk in chunks:
        for encoding in ("utf-8", "gbk", "latin-1"):
            try:
                text = chunk.decode(encoding).strip()
            except UnicodeDecodeError:
                continue
            if text and not any(ord(char) < 32 for char in text):
                decoded.append(Path(text).name)
                break
    with_suffix = [value for value in decoded if Path(value).suffix]
    return with_suffix[-1] if with_suffix else (decoded[-1] if decoded else None)


class _CompoundFile:
    def __init__(self, data: bytes):
        if len(data) < 512:
            raise ValueError("compound file too small")
        self.data = data
        self.sector_size = 1 << struct.unpack_from("<H", data, 30)[0]
        self.mini_sector_size = 1 << struct.unpack_from("<H", data, 32)[0]
        self.first_dir_sector = struct.unpack_from("<I", data, 48)[0]
        self.mini_cutoff = struct.unpack_from("<I", data, 56)[0]
        self.first_mini_fat_sector = struct.unpack_from("<I", data, 60)[0]
        self.num_mini_fat_sectors = struct.unpack_from("<I", data, 64)[0]
        fat_sector_count = struct.unpack_from("<I", data, 44)[0]
        difat = list(struct.unpack_from("<109I", data, 76))
        fat_sectors = [sector for sector in difat if sector not in {FREESECT, ENDOFCHAIN}][:fat_sector_count]
        self.fat: list[int] = []
        for sector in fat_sectors:
            sector_data = self._sector(sector)
            self.fat.extend(struct.unpack_from(f"<{self.sector_size // 4}I", sector_data))
        self.directory = self._read_directory()
        self.root = next((entry for entry in self.directory if entry["type"] == 5), None)
        self.mini_fat = self._read_mini_fat()

    def _sector(self, sector: int) -> bytes:
        start = 512 + sector * self.sector_size
        end = start + self.sector_size
        if end > len(self.data):
            raise ValueError("sector out of range")
        return self.data[start:end]

    def _chain(self, start_sector: int, *, mini: bool = False) -> list[int]:
        if start_sector in {FREESECT, ENDOFCHAIN}:
            return []
        table = self.mini_fat if mini else self.fat
        chain: list[int] = []
        current = start_sector
        seen: set[int] = set()
        while current not in {FREESECT, ENDOFCHAIN} and current not in seen:
            if current >= len(table):
                break
            chain.append(current)
            seen.add(current)
            current = table[current]
        return chain

    def _read_big_stream(self, start_sector: int, size: int | None = None) -> bytes:
        value = b"".join(self._sector(sector) for sector in self._chain(start_sector))
        return value[:size] if size is not None else value

    def _read_directory(self) -> list[dict]:
        data = self._read_big_stream(self.first_dir_sector)
        entries = []
        for offset in range(0, len(data), 128):
            entry = data[offset:offset + 128]
            if len(entry) < 128:
                continue
            name_length = struct.unpack_from("<H", entry, 64)[0]
            raw_name = entry[:max(0, name_length - 2)]
            try:
                name = raw_name.decode("utf-16le")
            except UnicodeDecodeError:
                name = ""
            entries.append({
                "name": name,
                "type": entry[66],
                "start": struct.unpack_from("<I", entry, 116)[0],
                "size": struct.unpack_from("<Q", entry, 120)[0],
            })
        return entries

    def _read_mini_fat(self) -> list[int]:
        if self.num_mini_fat_sectors == 0 or self.first_mini_fat_sector in {FREESECT, ENDOFCHAIN}:
            return []
        data = self._read_big_stream(self.first_mini_fat_sector, self.num_mini_fat_sectors * self.sector_size)
        return list(struct.unpack_from(f"<{len(data) // 4}I", data))

    def _read_mini_stream(self, start_sector: int, size: int) -> bytes:
        if not self.root:
            return b""
        root_stream = self._read_big_stream(self.root["start"], self.root["size"])
        parts = []
        for sector in self._chain(start_sector, mini=True):
            start = sector * self.mini_sector_size
            parts.append(root_stream[start:start + self.mini_sector_size])
        return b"".join(parts)[:size]

    def read_stream(self, entry: dict) -> bytes:
        if entry["size"] < self.mini_cutoff and entry["type"] != 5:
            return self._read_mini_stream(entry["start"], entry["size"])
        return self._read_big_stream(entry["start"], entry["size"])

    def stream_containing(self, name: str) -> bytes:
        target = name.lower()
        for entry in self.directory:
            if target in str(entry["name"]).lower():
                return self.read_stream(entry)
        raise KeyError(name)
