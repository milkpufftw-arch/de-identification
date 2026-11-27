"""Resolve user-selected paths without following Windows remote locations."""
from __future__ import annotations

import os
from pathlib import Path
import stat


def local_path(path: str | os.PathLike[str]) -> Path:
    selected = Path(path)
    if os.name != "nt":
        return selected.resolve()

    from ctypes import WinDLL, c_uint, c_wchar_p

    error = "請選擇本機磁碟上的一般檔案或資料夾。"
    if selected.drive and not selected.is_absolute():
        raise ValueError(error)
    selected = Path(os.path.abspath(selected))
    if (
        len(selected.drive) != 2
        or selected.drive[1] != ":"
        or not selected.drive[0].isascii()
        or not selected.drive[0].isalpha()
        or any(":" in part or Path(part).is_reserved() for part in selected.parts[1:])
    ):
        raise ValueError(error)

    drive_type = WinDLL("kernel32", use_last_error=True).GetDriveTypeW
    drive_type.argtypes = [c_wchar_p]
    drive_type.restype = c_uint
    if drive_type(selected.anchor) not in (2, 3, 5, 6):  # removable, fixed, CD, RAM
        raise ValueError(error)

    # Reject junctions, symlinks and on-demand cloud placeholders before
    # touching their children. An ordinary synced folder may still look local.
    for part in [*reversed(selected.parents), selected]:
        try:
            attributes = part.lstat().st_file_attributes
        except FileNotFoundError:
            continue
        except OSError:
            raise ValueError(error) from None
        if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(error)
    return selected
