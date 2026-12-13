import csv
import io
import re
from typing import Iterable, Sequence
from fastapi.responses import StreamingResponse

_FORMULA_PREFIX_CHARS = ("=", "+", "-", "@", "\t", "\r", "\n")
MAX_CSV_EXPORT_ROWS = 10000
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_csv_cell(value: object) -> str:
    """Prevent CSV / spreadsheet formula injection (CWE-1236) cleanly without corrupting numbers."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    text = str(value)
    if not text:
        return ""
    stripped = text.lstrip(" ")
    if text[0] in _FORMULA_PREFIX_CHARS or (stripped and stripped[0] in _FORMULA_PREFIX_CHARS):
        return "'" + text
    return text


def sanitize_filename(name: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", name).strip("._")
    return cleaned or "taskflow_report.csv"


def render_csv_bytes(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([sanitize_csv_cell(h) for h in headers])
    count = 0
    for row in rows:
        if count >= MAX_CSV_EXPORT_ROWS:
            break
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
        count += 1
    return buf.getvalue().encode("utf-8")


def build_csv_download_response(
    *,
    filename: str,
    headers: Sequence[str],
    rows: Iterable[Sequence[object]],
) -> StreamingResponse:
    safe_name = sanitize_filename(filename)
    if not safe_name.endswith(".csv"):
        safe_name = f"{safe_name}.csv"
    payload = render_csv_bytes(headers, rows)
    return StreamingResponse(
        iter([payload]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
