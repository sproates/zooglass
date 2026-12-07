"""Deterministic ZIP payloads shared by local and release preparation."""
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


def write_archive(path, entries):
    """Fixed timestamps, permissions, order and compression; no host path metadata."""
    with ZipFile(path, "w") as archive:
        for name, content in sorted(entries.items()):
            if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                raise ValueError("Unsafe archive entry")
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)

