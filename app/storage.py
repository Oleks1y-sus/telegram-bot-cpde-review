"""Збереження файлів: перевірка розширення, розміру та безпечне ім'я."""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path


class StorageError(Exception):
    """Помилка збереження файлу (повідомлення показується користувачу)."""


@dataclass(slots=True)
class StoredFile:
    path: Path
    original_name: str
    size: int
    sha256: str


def inspect_extension(name: str, allowed: set[str]) -> str:
    ext = Path(name or "").suffix.lower()
    if ext not in allowed:
        raise StorageError(
            "Непідтримуваний тип файлу. Дозволено: " + ", ".join(sorted(allowed))
        )
    return ext


def save_upload(data: bytes, original_name: str, settings) -> StoredFile:
    """Зберігає файл під випадковим ім'ям; шлях користувача не використовується."""
    if not data:
        raise StorageError("Файл порожній.")
    limit = settings.max_file_mb * 1024 * 1024
    if len(data) > limit:
        raise StorageError(f"Файл завеликий: максимум {settings.max_file_mb} МБ.")
    ext = inspect_extension(original_name, settings.allowed_extensions)

    safe_name = Path(original_name).name[:120]
    target = settings.upload_dir / f"{uuid.uuid4().hex}{ext}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return StoredFile(target, safe_name, len(data), hashlib.sha256(data).hexdigest())


def delete_upload(path: str | None) -> None:
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass
