"""Download headers that work for every file name."""
import re
from urllib.parse import quote


def attachment(filename: str) -> dict:
    """Content-Disposition for a download. HTTP headers only carry Latin letters, so a Hindi file name is sent in the
    encoded filename* form (RFC 5987) next to a plain fallback; quotes and line breaks can never reach the header."""
    clean = re.sub(r"[\x00-\x1f\x7f]+", " ", filename or "").strip() or "file"
    plain = re.sub(r"[^A-Za-z0-9 ._()-]+", "_", clean)
    return {"Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(clean, safe='')}"}
