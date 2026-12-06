"""
Secure document upload validation and private storage for YojanaGraph.

Enforces:
- Allowed types only: PNG, JPG, JPEG, PDF (validated by actual file bytes, not extension alone).
- Maximum size: 5 MB.
- Stored outside static/ in uploads/ using werkzeug.utils.secure_filename + random UUID.
- No public URL; caller deletes file after extraction unless student chooses to keep it.
"""

from __future__ import annotations

import io
from pathlib import Path
import re
import uuid

from PIL import Image
from werkzeug.utils import secure_filename


ALLOWED_UPLOAD_EXTENSIONS: frozenset[str] = frozenset({"png", "jpg", "jpeg", "pdf"})
MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 5 MB

# Common executable / archive magic prefixes to block explicitly
_DISALLOWED_SIGNATURES: tuple[bytes, ...] = (
    b"MZ",               # Windows PE / EXE / DLL
    b"\x7fELF",          # Linux ELF executable
    b"\xca\xfe\xba\xbe", # Mach-O fat / Java class
    b"\xcf\xfa\xed\xfe", # Mach-O 64-bit
    b"\xfe\xed\xfa\xcf", # Mach-O 64-bit BE
    b"#!",               # Shell / script shebang
    b"PK\x03\x04",       # ZIP / DOCX / JAR
)


class UploadValidationError(ValueError):
    """Raised when an uploaded file fails size, extension, or real content validation."""


def detect_real_file_type(content_bytes: bytes) -> tuple[str, str]:
    """
    Inspect real binary file content (magic bytes + structural parse) and return
    (canonical_ext, mime_type), or raise UploadValidationError.
    """
    if not content_bytes:
        raise UploadValidationError("Uploaded file is empty.")

    head = content_bytes[:1024]
    stripped_head = head.lstrip()

    for sig in _DISALLOWED_SIGNATURES:
        if head.startswith(sig):
            raise UploadValidationError(
                "Disallowed binary or executable file content detected."
            )

    # 1. PNG check
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        try:
            with Image.open(io.BytesIO(content_bytes)) as img:
                img.verify()
                if img.format != "PNG":
                    raise UploadValidationError("File content is not a valid PNG image.")
            return "png", "image/png"
        except UploadValidationError:
            raise
        except Exception as exc:
            raise UploadValidationError(f"Corrupted PNG image: {exc}") from exc

    # 2. JPEG check
    if head.startswith(b"\xff\xd8\xff"):
        try:
            with Image.open(io.BytesIO(content_bytes)) as img:
                img.verify()
                if img.format != "JPEG":
                    raise UploadValidationError("File content is not a valid JPEG image.")
            return "jpg", "image/jpeg"
        except UploadValidationError:
            raise
        except Exception as exc:
            raise UploadValidationError(f"Corrupted JPEG image: {exc}") from exc

    # 3. PDF check
    if stripped_head.startswith(b"%PDF-"):
        if b"%%EOF" not in content_bytes[-4096:] and b"obj" not in content_bytes[:4096]:
            raise UploadValidationError("Malformed PDF structure.")
        return "pdf", "application/pdf"

    raise UploadValidationError(
        "Unsupported or unrecognized file content. Only real PNG, JPG, JPEG, and PDF files are allowed."
    )


def validate_upload_bytes(filename: str, content_bytes: bytes) -> dict[str, object]:
    """Validate file size, extension, and real content type."""
    if not content_bytes:
        raise UploadValidationError("Uploaded file is empty.")
    if len(content_bytes) > MAX_UPLOAD_BYTES:
        raise UploadValidationError(
            f"File exceeds the 5 MB limit ({len(content_bytes) / (1024 * 1024):.2f} MB)."
        )

    safe_name = secure_filename(filename or "")
    if not safe_name or "." not in safe_name:
        raise UploadValidationError("Filename must include a valid extension (.png, .jpg, .jpeg, .pdf).")

    ext = safe_name.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise UploadValidationError(
            f"Unsupported extension '.{ext}'. Only PNG, JPG, JPEG, and PDF are allowed."
        )

    real_ext, real_mime = detect_real_file_type(content_bytes)
    normalized_ext = "jpg" if ext == "jpeg" else ext
    if normalized_ext != real_ext:
        raise UploadValidationError(
            f"File content ({real_mime}) does not match extension '.{ext}'."
        )

    return {
        "original_filename": safe_name,
        "extension": ext,
        "detected_mime": real_mime,
        "file_size_bytes": len(content_bytes),
    }


def save_secure_upload(
    filename: str,
    content_bytes: bytes,
    upload_dir: Path,
) -> dict[str, object]:
    """
    Validate real file content and store under uploads/ with UUID + secure_filename.
    """
    meta = validate_upload_bytes(filename, content_bytes)
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = str(meta["original_filename"])
    # Ensure safe_name stays strictly a filename
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", safe_name)
    stored_filename = f"{uuid.uuid4().hex}_{safe_name}"
    dest = (upload_dir / stored_filename).resolve()
    if dest.parent != upload_dir.resolve():
        raise UploadValidationError("Invalid storage path.")
    dest.write_bytes(content_bytes)
    return {
        **meta,
        "stored_filename": stored_filename,
        "stored_path": dest,
    }


def resolve_safe_upload_path(upload_dir: Path, stored_filename: str) -> Path | None:
    """Resolve stored_filename strictly inside upload_dir; return None if invalid."""
    if not stored_filename or "/" in stored_filename or "\\" in stored_filename:
        return None
    candidate = (upload_dir / stored_filename).resolve()
    if candidate.parent != upload_dir.resolve():
        return None
    return candidate


def delete_upload_file(upload_dir: Path, stored_filename: str) -> bool:
    """Delete an uploaded file from uploads/ if present."""
    target = resolve_safe_upload_path(upload_dir, stored_filename)
    if target is not None and target.exists() and target.is_file():
        target.unlink()
        return True
    return False
