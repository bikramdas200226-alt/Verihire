"""Shared response, validation, serialization, and notification helpers for VeriHire APIs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from db import utc_now_iso


@dataclass
class ApiResponse:
    """Structured HTTP response returned by API route handlers."""

    status: int
    payload: dict[str, Any]
    set_cookie_token: str | None = None
    clear_cookie: bool = False


def err_response(status: int, message: str) -> ApiResponse:
    """Build a uniform JSON error response."""
    return ApiResponse(status=status, payload={"error": message})


def require_str(body: dict[str, Any], field: str, label: str, max_len: int = 200) -> tuple[str | None, str | None]:
    """Validate a required non-empty string field within max_len."""
    val = str(body.get(field, "")).strip()
    if not val:
        return None, f"{label} is required."
    if len(val) > max_len:
        return None, f"{label} must be at most {max_len} characters."
    return val, None


def parse_skills(raw: Any) -> list[str]:
    """Normalize skills from JSON string or list/comma-separated input."""
    if isinstance(raw, list):
        items = [str(s).strip() for s in raw if str(s).strip()]
    elif isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                loaded = json.loads(text)
                items = [str(s).strip() for s in loaded if str(s).strip()] if isinstance(loaded, list) else []
            except json.JSONDecodeError:
                items = [s.strip() for s in text.split(",") if s.strip()]
        else:
            items = [s.strip() for s in text.split(",") if s.strip()]
    else:
        items = []

    seen: set[str] = set()
    unique: list[str] = []
    for item in items[:20]:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            unique.append(item[:40])
    return unique


def serialize_company(row: Any) -> dict[str, Any]:
    """Convert a company DB row into an API dictionary."""
    return {
        "id": row["id"],
        "name": row["name"],
        "slug": row["slug"],
        "domain": row["domain"],
        "website": row["website"],
        "registration_id": row["registration_id"],
        "industry": row["industry"],
        "company_size": row["company_size"],
        "founded_year": row["founded_year"],
        "headquarters": row["headquarters"],
        "about": row["about"],
        "is_verified": bool(row["is_verified"]),
        "verification_notes": row["verification_notes"],
        "logo_color": row["logo_color"],
        "dns_token": row["dns_token"] if "dns_token" in row.keys() else "",
        "dns_verified": bool(row["dns_verified"]) if "dns_verified" in row.keys() else False,
        "verification_doc_url": row["verification_doc_url"] if "verification_doc_url" in row.keys() else "",
        "created_at": row["created_at"],
    }


def serialize_user(row: Any, company_row: Any | None = None) -> dict[str, Any]:
    """Convert a user DB row into a safe API dictionary (never leaks password hash)."""
    data: dict[str, Any] = {
        "id": row["id"],
        "role": row["role"],
        "full_name": row["full_name"],
        "email": row["email"],
        "headline": row["headline"],
        "bio": row["bio"],
        "location": row["location"],
        "skills": parse_skills(row["skills"]),
        "institution_or_title": row["institution_or_title"],
        "experience_years": row["experience_years"],
        "graduation_year": row["graduation_year"],
        "resume_url": row["resume_url"],
        "office_id": row["office_id"],
        "company_id": row["company_id"],
        "office_verified": bool(row["office_verified"]),
        "is_admin": bool(row["is_admin"]) if "is_admin" in row.keys() else False,
        "created_at": row["created_at"],
    }
    if company_row is not None:
        data["company"] = serialize_company(company_row)
    return data


def create_notification(
    conn: Any,
    user_id: int,
    kind: str,
    title: str,
    body: str,
    link_view: str = "feed",
) -> None:
    """Persist an in-app notification for a user."""
    conn.execute(
        """
        INSERT INTO notifications (user_id, kind, title, body, link_view, is_read, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (user_id, kind[:40], title[:140], body[:300], link_view[:40], utc_now_iso()),
    )
