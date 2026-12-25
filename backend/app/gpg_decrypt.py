"""Detect KMyMoney source format and decrypt PGP files in memory."""

from __future__ import annotations

import os
import re
import subprocess

from backend.app.models import SourceFormat

MAX_KMY_BYTES = 128 * 1024 * 1024
_UTF8_BOM = b"\xef\xbb\xbf"
_KMY_ROOT_RE = re.compile(rb"<KMYMONEY(?:-FILE)?(?:[\s/>]|$)")
_GPG_ENV_KEYS = (
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XDG_RUNTIME_DIR",
    "DBUS_SESSION_BUS_ADDRESS",
    "GPG_TTY",
    "GPG_AGENT_INFO",
    "PATH",
    "HOME",
)
_DECRYPT_ERROR = (
    "Не удалось расшифровать файл. Подтвердите запрос pinentry внутри "
    "контейнера или загрузите уже расшифрованный .kmy."
)
_EMPTY_ERROR = "Файл пуст. Загрузите файл .kmy."
_TOO_LARGE_ERROR = (
    "Файл слишком большой: максимальный размер — 128 МиБ. "
    "Загрузите файл .kmy меньшего размера."
)
_NOT_KMY_XML_ERROR = (
    "Файл похож на XML, но не является файлом KMyMoney. "
    "Загрузите файл .kmy или уже расшифрованный .kmy."
)
_INVALID_INPUT_ERROR = "Некорректный формат входных данных. Загрузите файл .kmy."

__all__ = [
    "KmyDecryptError",
    "MAX_KMY_BYTES",
    "SourceFormat",
    "decode_kmy",
    "detect_source",
]


class KmyDecryptError(Exception):
    """Raised when KMyMoney input cannot be validated or decrypted safely."""


def _leading_payload(data: bytes) -> bytes:
    payload = bytes(data).lstrip()
    if payload.startswith(_UTF8_BOM):
        payload = payload[len(_UTF8_BOM) :].lstrip()
    return payload


def _contains_kmy_root(payload: bytes) -> bool:
    return _KMY_ROOT_RE.search(payload) is not None


def detect_source(data: bytes) -> SourceFormat:
    """Return ``"xml"`` for KMyMoney XML bytes, otherwise ``"pgp"``."""
    payload = _leading_payload(data)
    starts_with_declaration = payload.startswith(b"<?xml")
    starts_with_kmy_root = payload.startswith(b"<KMYMONEY") and (
        _KMY_ROOT_RE.match(payload) is not None
    )
    if (starts_with_declaration or starts_with_kmy_root) and _contains_kmy_root(
        payload
    ):
        return "xml"
    return "pgp"


def _gpg_env() -> dict[str, str]:
    return {key: os.environ[key] for key in _GPG_ENV_KEYS if key in os.environ}


def decode_kmy(data: bytes, timeout_s: float = 180.0) -> tuple[bytes, SourceFormat]:
    """Return KMyMoney XML bytes unchanged or decrypt PGP via gpg stdin->stdout."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise KmyDecryptError(_INVALID_INPUT_ERROR)
    payload = bytes(data)
    if not payload:
        raise KmyDecryptError(_EMPTY_ERROR)
    if len(payload) > MAX_KMY_BYTES:
        raise KmyDecryptError(_TOO_LARGE_ERROR)

    source_format = detect_source(payload)
    if source_format == "xml":
        return payload, "xml"

    leading = _leading_payload(payload)
    if leading.startswith(b"<"):
        raise KmyDecryptError(_NOT_KMY_XML_ERROR)

    try:
        result = subprocess.run(
            ["gpg", "--quiet", "--decrypt"],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_s,
            shell=False,
            env=_gpg_env(),
        )
    except (subprocess.TimeoutExpired, OSError):
        raise KmyDecryptError(_DECRYPT_ERROR) from None

    if result.returncode != 0:
        raise KmyDecryptError(_DECRYPT_ERROR)

    output = result.stdout
    if not isinstance(output, (bytes, bytearray, memoryview)):
        raise KmyDecryptError(_DECRYPT_ERROR)
    decrypted = bytes(output)
    if len(decrypted) > MAX_KMY_BYTES:
        raise KmyDecryptError(_TOO_LARGE_ERROR)
    if not decrypted or detect_source(decrypted) != "xml":
        raise KmyDecryptError(_DECRYPT_ERROR)
    return decrypted, "pgp"
