from dataclasses import dataclass
import hashlib
import json
import os
import re
from typing import Optional
from fastapi import status
from app.core.config import Settings
from app.core.exceptions import AppError

DANGEROUS_EXTENSIONS = {
    ".exe",
    ".dll",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".sh",
    ".bash",
    ".zsh",
    ".vbs",
    ".js",
    ".mjs",
    ".cjs",
    ".html",
    ".htm",
    ".xhtml",
    ".svg",
    ".php",
    ".phtml",
    ".py",
    ".pl",
    ".rb",
    ".jar",
    ".war",
    ".scr",
    ".com",
    ".hta",
}

_EXT_TO_CANONICAL_MIME: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".md": "text/markdown",
    ".json": "application/json",
    ".zip": "application/zip",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_MIME_ALIASES: dict[str, set[str]] = {
    "image/jpeg": {"image/jpeg", "image/jpg", "image/pjpeg"},
    "text/markdown": {"text/markdown", "text/x-markdown", "text/plain"},
    "text/csv": {"text/csv", "application/csv", "text/plain"},
    "application/json": {"application/json", "text/json", "text/plain"},
    "application/zip": {"application/zip", "application/x-zip-compressed"},
}

_MACHO_MAGICS = (
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class ValidatedUpload:
    original_filename: str
    extension: str
    mime_type: str
    size_bytes: int
    checksum_sha256: str


def sanitize_filename(raw_filename: Optional[str]) -> tuple[str, str]:
    """Validate and sanitize an uploaded filename against traversal and dangerous characters."""
    if not raw_filename or not raw_filename.strip():
        raise AppError(
            "Filename is required",
            code="attachment_filename_invalid",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if "\x00" in raw_filename or "/" in raw_filename or "\\" in raw_filename or ".." in raw_filename:
        raise AppError(
            "Unsafe filename or path traversal sequence detected",
            code="attachment_filename_unsafe",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if _CONTROL_CHAR_RE.search(raw_filename):
        raise AppError(
            "Filename contains invalid control characters",
            code="attachment_filename_invalid",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    cleaned = raw_filename.strip().replace('"', "")
    if not cleaned or cleaned in {".", ".."}:
        raise AppError(
            "Filename is invalid",
            code="attachment_filename_invalid",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if len(cleaned) > 255:
        raise AppError(
            "Filename exceeds 255 characters",
            code="attachment_filename_too_long",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    _, ext = os.path.splitext(cleaned)
    ext_lower = ext.lower()
    if not ext_lower:
        raise AppError(
            "File extension is required",
            code="attachment_extension_required",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if ext_lower in DANGEROUS_EXTENSIONS:
        raise AppError(
            f"File extension '{ext_lower}' is blocked for security reasons",
            code="attachment_extension_blocked",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    return cleaned, ext_lower


def _has_dangerous_magic_bytes(data: bytes) -> Optional[str]:
    """Detect executable or active HTML/SVG/script signatures regardless of filename extension."""
    if data.startswith(b"MZ"):
        return "Executable PE/MZ content is not permitted"
    if data.startswith(b"\x7fELF"):
        return "Executable ELF binary content is not permitted"
    if any(data.startswith(sig) for sig in _MACHO_MAGICS):
        return "Executable Mach-O binary content is not permitted"
    if data.startswith(b"#!"):
        return "Shell or script shebang content is not permitted"

    head = data[:512].lstrip().lower()
    if head.startswith(b"<?php"):
        return "PHP script content is not permitted"
    if (
        head.startswith(b"<!doctype html")
        or head.startswith(b"<html")
        or head.startswith(b"<script")
        or head.startswith(b"<svg")
        or (head.startswith(b"<?xml") and b"<svg" in head)
    ):
        return "Active HTML or SVG markup content is not permitted"

    return None


def _matches_expected_signature(ext: str, data: bytes) -> bool:
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return data.startswith(b"GIF87a") or data.startswith(b"GIF89a")
    if ext == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".pdf":
        return data.lstrip().startswith(b"%PDF-")
    if ext in {".zip", ".docx", ".xlsx"}:
        return data.startswith(b"PK\x03\x04") or data.startswith(b"PK\x05\x06")
    if ext in {".txt", ".csv", ".md"}:
        if b"\x00" in data:
            return False
        try:
            data.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    if ext == ".json":
        if b"\x00" in data:
            return False
        try:
            text_val = data.decode("utf-8")
            json.loads(text_val)
            return True
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            return False
    return False


def validate_upload_payload(
    *,
    raw_filename: Optional[str],
    declared_mime: Optional[str],
    data: bytes,
    settings: Settings,
) -> ValidatedUpload:
    """Validate filename, byte size, declared MIME compatibility, and magic bytes."""
    cleaned_name, ext = sanitize_filename(raw_filename)

    if ext not in settings.allowed_attachment_extensions:
        raise AppError(
            f"File extension '{ext}' is not in the allowed upload policy",
            code="attachment_extension_not_allowed",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    size_bytes = len(data)
    if size_bytes == 0:
        raise AppError(
            "Empty file uploads are not permitted",
            code="attachment_empty_file",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if size_bytes > settings.MAX_UPLOAD_BYTES:
        raise AppError(
            f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_BYTES} bytes",
            code="attachment_too_large",
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        )

    dangerous_reason = _has_dangerous_magic_bytes(data)
    if dangerous_reason is not None:
        raise AppError(
            dangerous_reason,
            code="attachment_magic_bytes_rejected",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    canonical_mime = _EXT_TO_CANONICAL_MIME.get(ext)
    if canonical_mime is None or canonical_mime not in settings.allowed_attachment_mime_types:
        raise AppError(
            f"Unsupported attachment type '{ext}'",
            code="attachment_mime_not_allowed",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if not _matches_expected_signature(ext, data):
        raise AppError(
            f"File content does not match expected format for '{ext}'",
            code="attachment_content_mismatch",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if declared_mime:
        normalized_declared = declared_mime.split(";")[0].strip().lower()
        if normalized_declared and normalized_declared != "application/octet-stream":
            allowed_declared = _MIME_ALIASES.get(canonical_mime, {canonical_mime})
            if normalized_declared not in allowed_declared:
                raise AppError(
                    f"Declared MIME type '{normalized_declared}' does not match '{canonical_mime}'",
                    code="attachment_mime_mismatch",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

    checksum = hashlib.sha256(data).hexdigest()
    return ValidatedUpload(
        original_filename=cleaned_name,
        extension=ext,
        mime_type=canonical_mime,
        size_bytes=size_bytes,
        checksum_sha256=checksum,
    )
