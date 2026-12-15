"""Stable, versioned complaint identity."""

import hashlib
import json
import unicodedata
from uuid import UUID

FINGERPRINT_VERSION = 1


def normalize_reference(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).strip()
    return "".join(
        str(unicodedata.decimal(char)) if char.isdecimal() else char for char in value
    ).casefold()


def issue_fingerprint(
    *,
    order_id: UUID,
    order_line_id: UUID | None,
    quantity: int | None,
    issue_type: str,
    incident_reference: str,
) -> str:
    if (order_line_id is None) != (quantity is None) or (quantity is not None and quantity < 1):
        raise ValueError("a line and positive affected quantity must be supplied together")
    incident = normalize_reference(incident_reference)
    if not incident:
        raise ValueError("an incident reference is required")
    payload = [
        FINGERPRINT_VERSION,
        str(order_id),
        str(order_line_id) if order_line_id else None,
        quantity,
        normalize_reference(issue_type),
        incident,
    ]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return f"v{FINGERPRINT_VERSION}:{hashlib.sha256(encoded).hexdigest()}"
