import phonenumbers
from fastapi import HTTPException
from sqlalchemy import inspect

from ..models import AuditLog


def audit(db, business_id, user_id, action: str, entity: str, entity_id="", **detail) -> None:
    db.add(AuditLog(business_id=business_id, user_id=user_id, action=action, entity=entity,
                    entity_id=str(entity_id), detail=detail))


def normalize_phone(raw: str, region: str) -> str:
    """Return E.164 (+919876543210) or reject the number."""
    try:
        parsed = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException:
        raise HTTPException(422, f"'{raw}' is not a valid phone number")
    if not phonenumbers.is_valid_number(parsed):
        raise HTTPException(422, f"'{raw}' is not a valid phone number")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def row_dict(row, exclude: tuple[str, ...] = ()) -> dict:
    return {a.key: getattr(row, a.key) for a in inspect(row).mapper.column_attrs if a.key not in exclude}


def csv_safe(value) -> str:
    """Stop spreadsheet apps from treating member-entered text as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
