"""Authentication, Argon2 password hashing, corporate domain & Office ID verification."""

from __future__ import annotations

import re
import secrets
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import urlparse

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from db import utc_future_iso, utc_now_iso

_ph = PasswordHasher()

SESSION_COOKIE_NAME = "verihire_session"
SESSION_TTL_DAYS = 7

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
OFFICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_]{2,23}$")

FREE_EMAIL_DOMAINS = frozenset({
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "yahoo.co.uk",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "msn.com",
    "icloud.com",
    "me.com",
    "mac.com",
    "protonmail.com",
    "proton.me",
    "aol.com",
    "zoho.com",
    "gmx.com",
    "yandex.com",
    "mail.com",
    "rediffmail.com",
    "tutanota.com",
    "fastmail.com",
})


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against an Argon2 hash."""
    try:
        return bool(_ph.verify(password_hash, password))
    except (VerifyMismatchError, InvalidHashError):
        return False


def is_valid_email(email: str) -> bool:
    """Return True if email looks syntactically valid."""
    return bool(EMAIL_RE.match(email.strip()))


def extract_email_domain(email: str) -> str:
    """Extract lowercase domain part from an email address."""
    parts = email.strip().lower().split("@")
    return parts[1] if len(parts) == 2 else ""


def is_corporate_email(email: str) -> tuple[bool, str]:
    """Ensure email is syntactically valid and NOT a free/personal email domain."""
    if not is_valid_email(email):
        return False, "Please enter a valid corporate email address."
    domain = extract_email_domain(email)
    if domain in FREE_EMAIL_DOMAINS or any(domain.endswith(f".{free}") for free in FREE_EMAIL_DOMAINS):
        return (
            False,
            f"Personal email domains (@{domain}) are not permitted for HR accounts. "
            "Please use your verified official company email.",
        )
    return True, ""


def extract_website_host(website: str) -> str:
    """Extract normalized host (without leading www.) from a URL or domain string."""
    raw = website.strip().lower()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def domains_match(email_domain: str, website_host: str) -> bool:
    """Check whether the corporate email domain matches or is a subdomain of the company website."""
    if not email_domain or not website_host:
        return False
    return email_domain == website_host or email_domain.endswith(f".{website_host}")


def is_valid_office_id(office_id: str) -> bool:
    """Validate HR Office/Employee ID format (4-24 alphanumeric/dash/underscore chars with a digit)."""
    cleaned = office_id.strip()
    if not OFFICE_ID_RE.match(cleaned):
        return False
    return any(ch.isdigit() for ch in cleaned) and any(ch.isalpha() for ch in cleaned)


def generate_otp() -> str:
    """Generate a cryptographically random 6-digit verification code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def create_session(conn: Any, user_id: int) -> str:
    """Create and persist a new session token for a user."""
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token, user_id, utc_now_iso(), utc_future_iso(days=SESSION_TTL_DAYS)),
    )
    conn.commit()
    return token


def delete_session(conn: Any, token: str) -> None:
    """Revoke a session token."""
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()


def extract_session_token(headers: Any) -> str | None:
    """Read session token from HttpOnly cookie or Authorization Bearer header."""
    auth_header = headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token

    cookie_header = headers.get("Cookie", "")
    if not cookie_header:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header)
    except Exception:
        return None
    morsel = cookie.get(SESSION_COOKIE_NAME)
    return morsel.value if morsel else None


def get_current_user(conn: Any, headers: Any) -> Any | None:
    """Look up the authenticated user from the request's session token, if valid and unexpired."""
    token = extract_session_token(headers)
    if not token:
        return None
    row = conn.execute(
        """
        SELECT u.*, s.expires_at AS session_expires_at
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = ?
        """,
        (token,),
    ).fetchone()
    if row is None:
        return None
    if row["session_expires_at"] < utc_now_iso():
        delete_session(conn, token)
        return None
    return row


MAX_AUTH_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


def check_rate_limit(conn: Any, key: str) -> tuple[bool, str]:
    """Return (allowed, error_message) for a rate-limit key."""
    row = conn.execute("SELECT * FROM rate_limits WHERE key = ?", (key,)).fetchone()
    if row is None:
        return True, ""
    now = utc_now_iso()
    if row["locked_until"] and row["locked_until"] > now:
        return (
            False,
            f"Too many failed attempts. Please wait until {row['locked_until']} UTC and try again.",
        )
    return True, ""


def record_failed_attempt(conn: Any, key: str) -> None:
    """Increment failed attempts and lock out for LOCKOUT_MINUTES after MAX_AUTH_ATTEMPTS."""
    now = utc_now_iso()
    row = conn.execute("SELECT * FROM rate_limits WHERE key = ?", (key,)).fetchone()
    if row is None or (row["locked_until"] and row["locked_until"] <= now):
        conn.execute(
            """
            INSERT INTO rate_limits (key, attempts, window_start, locked_until)
            VALUES (?, 1, ?, NULL)
            ON CONFLICT(key) DO UPDATE SET attempts = 1, window_start = ?, locked_until = NULL
            """,
            (key, now, now),
        )
        conn.commit()
        return

    attempts = int(row["attempts"]) + 1
    locked_until = utc_future_iso(minutes=LOCKOUT_MINUTES) if attempts >= MAX_AUTH_ATTEMPTS else None
    conn.execute(
        "UPDATE rate_limits SET attempts = ?, locked_until = ? WHERE key = ?",
        (attempts, locked_until, key),
    )
    conn.commit()


def reset_rate_limit(conn: Any, key: str) -> None:
    """Clear failed attempt counter on successful authentication/verification."""
    conn.execute("DELETE FROM rate_limits WHERE key = ?", (key,))
    conn.commit()
