"""Política de leitura; nenhuma expiração física antes de homologação."""
from datetime import datetime, timezone
import re

PAGE_SIZE = 50
CACHE_SECONDS = 15 * 60
RETENTION_HOURS = 24

def parse_cursor(before, before_id):
    if not before and not before_id:
        return "", ""
    if not before or len(before) > 40 or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", before_id):
        raise ValueError("Cursor inválido.")
    try:
        date = datetime.fromisoformat(before.replace("Z", "+00:00"))
        if date.tzinfo is None:
            raise ValueError()
        before = date.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError):
        raise ValueError("Cursor inválido.") from None
    return before, before_id

def merge_page(pages, remote_more):
    """Merge por identidade da linha e ordenação estável, inclusive empates."""
    by_id = {}
    for page in pages:
        for row in page:
            if isinstance(row, dict) and row.get("id") and row.get("timestamp"):
                by_id[str(row["id"])] = row
    rows = sorted(by_id.values(), key=lambda row: (str(row["timestamp"]), str(row["id"])))
    more = remote_more or len(rows) > PAGE_SIZE
    rows = rows[-PAGE_SIZE:]
    return rows, {
        "hasMore": bool(more), "before": rows[0]["timestamp"] if rows else None,
        "beforeId": rows[0]["id"] if rows else None, "pageSize": PAGE_SIZE,
        "cacheSeconds": CACHE_SECONDS, "retentionHours": RETENTION_HOURS,
        "automaticDeletion": False,
    }
