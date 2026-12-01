"""Extended API handlers: uploads, DNS TXT checks, admin review, follows, connections, messages, notifications."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen

from api_common import (
    ApiResponse,
    create_notification,
    err_response,
    parse_skills,
    require_str,
    serialize_company,
)
from db import utc_now_iso

BASE_DIR = Path(__file__).resolve().parent
MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB
UPLOAD_NAME_RE = re.compile(r"^[a-f0-9]{24}\.(pdf|png|jpg|jpeg)$")

MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}


def get_uploads_dir() -> Path:
    """Resolve uploads directory (supports test overrides via VERIHIRE_UPLOADS_DIR)."""
    override = os.environ.get("VERIHIRE_UPLOADS_DIR")
    path = Path(override) if override else (BASE_DIR / "uploads")
    path.mkdir(parents=True, exist_ok=True)
    return path


def handle_upload(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    """Handle base64 file uploads for candidate resumes and HR company documents."""
    if current_user is None:
        return err_response(401, "Authentication required to upload files.")

    kind = str(body.get("kind", "resume")).strip().lower()
    if kind not in {"resume", "company_doc"}:
        return err_response(400, "Upload kind must be 'resume' or 'company_doc'.")
    if kind == "company_doc" and (current_user["role"] != "hr" or not current_user["company_id"]):
        return err_response(403, "Only HR accounts can upload company verification documents.")

    filename = str(body.get("filename", "")).strip()
    ext = Path(filename).suffix.lower()
    if ext not in MAGIC_SIGNATURES:
        return err_response(400, "Only PDF, PNG, JPG, or JPEG files are supported.")
    if kind == "resume" and ext != ".pdf":
        return err_response(400, "Please upload your resume as a PDF file (.pdf).")

    raw_b64 = str(body.get("data_base64", "")).strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    if not raw_b64:
        return err_response(400, "File data is empty.")

    try:
        decoded = base64.b64decode(raw_b64, validate=True)
    except Exception:
        return err_response(400, "Invalid base64 file encoding.")

    if len(decoded) == 0 or len(decoded) > MAX_UPLOAD_BYTES:
        return err_response(400, "Uploaded file must be between 1 byte and 2 MB.")

    valid_sigs = MAGIC_SIGNATURES[ext]
    if not any(decoded.startswith(sig) for sig in valid_sigs):
        return err_response(400, f"File content does not match a valid {ext.upper()} document.")

    safe_name = f"{secrets.token_hex(12)}{ext}"
    dest = get_uploads_dir() / safe_name
    dest.write_bytes(decoded)
    url = f"/api/uploads/{safe_name}"

    if kind == "resume":
        conn.execute("UPDATE users SET resume_url = ? WHERE id = ?", (url, current_user["id"]))
    else:
        conn.execute(
            "UPDATE companies SET verification_doc_url = ? WHERE id = ?",
            (url, current_user["company_id"]),
        )
    conn.commit()
    return ApiResponse(201, {"url": url, "filename": safe_name, "kind": kind})


def handle_verify_dns(conn: Any, current_user: Any | None, company_id: int) -> ApiResponse:
    """Verify corporate DNS TXT record for a company domain via DNS-over-HTTPS."""
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "HR authentication required.")
    if current_user["company_id"] != company_id:
        return err_response(403, "You can only verify DNS for your own company.")

    comp = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    if comp is None:
        return err_response(404, "Company not found.")

    dns_token = comp["dns_token"] or f"verihire-site-verify={secrets.token_hex(8)}"
    if not comp["dns_token"]:
        conn.execute("UPDATE companies SET dns_token = ? WHERE id = ?", (dns_token, company_id))
        conn.commit()

    domain = comp["domain"]
    found = False
    lookup_error = ""
    try:
        req = Request(
            f"https://dns.google/resolve?name={quote(domain)}&type=TXT",
            headers={"Accept": "application/json"},
        )
        with urlopen(req, timeout=4) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for ans in payload.get("Answer", []):
            txt_val = str(ans.get("data", "")).strip('"')
            if dns_token in txt_val:
                found = True
                break
    except Exception as exc:
        lookup_error = str(exc)

    if found:
        conn.execute("UPDATE companies SET dns_verified = 1 WHERE id = ?", (company_id,))
        conn.commit()
        updated = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
        return ApiResponse(
            200,
            {
                "verified": True,
                "company": serialize_company(updated),
                "message": f"DNS TXT record verified for {domain}!",
            },
        )

    msg = f"Add a TXT record on '{domain}' with value '{dns_token}' at your DNS provider, then click Verify DNS again."
    if lookup_error:
        msg += f" (DNS lookup note: {lookup_error})"
    return ApiResponse(
        200,
        {
            "verified": False,
            "domain": domain,
            "dns_token": dns_token,
            "message": msg,
        },
    )


def handle_toggle_follow_company(conn: Any, current_user: Any | None, company_id: int) -> ApiResponse:
    """Follow or unfollow a company to receive notifications for new verified jobs."""
    if current_user is None:
        return err_response(401, "Please sign in to follow companies.")
    comp = conn.execute("SELECT id, name FROM companies WHERE id = ?", (company_id,)).fetchone()
    if comp is None:
        return err_response(404, "Company not found.")

    existing = conn.execute(
        "SELECT 1 FROM company_follows WHERE user_id = ? AND company_id = ?",
        (current_user["id"], company_id),
    ).fetchone()
    if existing:
        conn.execute(
            "DELETE FROM company_follows WHERE user_id = ? AND company_id = ?",
            (current_user["id"], company_id),
        )
        following = False
    else:
        conn.execute(
            "INSERT INTO company_follows (user_id, company_id, created_at) VALUES (?, ?, ?)",
            (current_user["id"], company_id, utc_now_iso()),
        )
        following = True
    conn.commit()

    cnt = conn.execute(
        "SELECT COUNT(*) AS cnt FROM company_follows WHERE company_id = ?",
        (company_id,),
    ).fetchone()["cnt"]
    return ApiResponse(200, {"company_id": company_id, "is_following": following, "followers_count": cnt})


def handle_admin_list_companies(conn: Any, current_user: Any | None) -> ApiResponse:
    """Return all companies with verification audit metadata for platform moderators."""
    if current_user is None or not current_user["is_admin"]:
        return err_response(403, "Platform moderator privileges required.")

    rows = conn.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM users u WHERE u.company_id = c.id AND u.role = 'hr') AS hr_count,
               (SELECT COUNT(*) FROM users u WHERE u.company_id = c.id AND u.role = 'hr' AND u.office_verified = 1) AS verified_hr_count
        FROM companies c
        ORDER BY c.is_verified ASC, c.id DESC
        """
    ).fetchall()

    companies = []
    for r in rows:
        item = serialize_company(r)
        item["hr_count"] = r["hr_count"]
        item["verified_hr_count"] = r["verified_hr_count"]
        companies.append(item)
    return ApiResponse(200, {"companies": companies})


def handle_admin_review_company(
    conn: Any,
    current_user: Any | None,
    company_id: int,
    body: dict[str, Any],
) -> ApiResponse:
    """Approve or revoke genuine company verification & DNS status by moderator."""
    if current_user is None or not current_user["is_admin"]:
        return err_response(403, "Platform moderator privileges required.")

    comp = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    if comp is None:
        return err_response(404, "Company not found.")

    is_verified = 1 if body.get("is_verified", comp["is_verified"]) else 0
    dns_verified = 1 if body.get("dns_verified", comp["dns_verified"]) else 0
    notes = str(body.get("verification_notes", comp["verification_notes"])).strip()[:400]

    conn.execute(
        "UPDATE companies SET is_verified = ?, dns_verified = ?, verification_notes = ? WHERE id = ?",
        (is_verified, dns_verified, notes, company_id),
    )

    # Notify company HRs
    hr_rows = conn.execute(
        "SELECT id FROM users WHERE company_id = ? AND role = 'hr'",
        (company_id,),
    ).fetchall()
    status_label = "Verified" if is_verified else "Under Review"
    for hr in hr_rows:
        create_notification(
            conn,
            int(hr["id"]),
            "verification",
            f"Company Verification {status_label}",
            f"Moderator updated {comp['name']} verification status to {status_label}.",
            "workspace",
        )
    conn.commit()
    updated = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    return ApiResponse(200, {"company": serialize_company(updated)})


def handle_network(
    conn: Any,
    current_user: Any | None,
    query: dict[str, list[str]],
) -> ApiResponse:
    """List community members (students, professionals, verified HRs) and connection statuses."""
    q = (query.get("q", [""])[0] or "").strip().lower()
    role_filter = (query.get("role", ["all"])[0] or "all").strip().lower()

    rows = conn.execute(
        """
        SELECT u.id, u.role, u.full_name, u.headline, u.location, u.skills,
               u.institution_or_title, u.experience_years, u.graduation_year,
               u.office_id, u.office_verified, c.name AS company_name
        FROM users u
        LEFT JOIN companies c ON c.id = u.company_id
        WHERE u.is_admin = 0
        ORDER BY u.office_verified DESC, u.id DESC
        """
    ).fetchall()

    conn_map: dict[int, tuple[int, str, str]] = {}
    pending_incoming: list[dict[str, Any]] = []
    if current_user is not None:
        conns = conn.execute(
            """
            SELECT c.*, req.full_name AS req_name, req.headline AS req_headline, req.role AS req_role
            FROM connections c
            JOIN users req ON req.id = c.requester_id
            WHERE c.requester_id = ? OR c.recipient_id = ?
            """,
            (current_user["id"], current_user["id"]),
        ).fetchall()
        for c in conns:
            cid = int(c["id"])
            if int(c["requester_id"]) == int(current_user["id"]):
                peer_id = int(c["recipient_id"])
                rel = "connected" if c["status"] == "accepted" else ("pending_sent" if c["status"] == "pending" else "declined")
                conn_map[peer_id] = (cid, rel, c["status"])
            else:
                peer_id = int(c["requester_id"])
                rel = "connected" if c["status"] == "accepted" else ("pending_received" if c["status"] == "pending" else "declined")
                conn_map[peer_id] = (cid, rel, c["status"])
                if c["status"] == "pending":
                    pending_incoming.append(
                        {
                            "connection_id": cid,
                            "requester_id": peer_id,
                            "full_name": c["req_name"],
                            "headline": c["req_headline"],
                            "role": c["req_role"],
                            "created_at": c["created_at"],
                        }
                    )

    people = []
    for r in rows:
        uid = int(r["id"])
        if current_user is not None and uid == int(current_user["id"]):
            continue
        if role_filter != "all" and r["role"] != role_filter:
            continue
        skills = parse_skills(r["skills"])
        if q:
            hay = f"{r['full_name']} {r['headline']} {r['institution_or_title']} {r['location']} {' '.join(skills)} {r['company_name'] or ''}".lower()
            if q not in hay:
                continue
        c_info = conn_map.get(uid)
        people.append(
            {
                "id": uid,
                "role": r["role"],
                "full_name": r["full_name"],
                "headline": r["headline"],
                "location": r["location"],
                "skills": skills,
                "institution_or_title": r["institution_or_title"],
                "experience_years": r["experience_years"],
                "graduation_year": r["graduation_year"],
                "office_id": r["office_id"],
                "office_verified": bool(r["office_verified"]),
                "company_name": r["company_name"],
                "connection_id": c_info[0] if c_info else None,
                "connection_status": c_info[1] if c_info else "none",
            }
        )

    return ApiResponse(200, {"people": people, "pending_incoming": pending_incoming})


def handle_connection_request(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    """Send a peer connection request."""
    if current_user is None:
        return err_response(401, "Please sign in to connect with members.")
    try:
        recipient_id = int(body.get("recipient_id", 0))
    except (TypeError, ValueError):
        return err_response(400, "Invalid recipient_id.")

    if recipient_id <= 0 or recipient_id == int(current_user["id"]):
        return err_response(400, "Cannot connect with yourself.")

    target = conn.execute("SELECT id, full_name FROM users WHERE id = ?", (recipient_id,)).fetchone()
    if target is None:
        return err_response(404, "User not found.")

    existing = conn.execute(
        """
        SELECT id, status FROM connections
        WHERE (requester_id = ? AND recipient_id = ?) OR (requester_id = ? AND recipient_id = ?)
        """,
        (current_user["id"], recipient_id, recipient_id, current_user["id"]),
    ).fetchone()
    if existing is not None:
        return err_response(409, f"Connection already exists ({existing['status']}).")

    cid = conn.insert_returning_id(
        "INSERT INTO connections (requester_id, recipient_id, status, created_at) VALUES (?, ?, 'pending', ?)",
        (current_user["id"], recipient_id, utc_now_iso()),
    )
    create_notification(
        conn,
        recipient_id,
        "connection",
        f"Connection Request from {current_user['full_name']}",
        current_user["headline"] or "Wants to connect on VeriHire.",
        "network",
    )
    conn.commit()
    return ApiResponse(201, {"connection_id": cid, "status": "pending"})


def handle_connection_respond(
    conn: Any,
    current_user: Any | None,
    connection_id: int,
    body: dict[str, Any],
) -> ApiResponse:
    """Accept or decline a pending connection request."""
    if current_user is None:
        return err_response(401, "Authentication required.")

    row = conn.execute("SELECT * FROM connections WHERE id = ?", (connection_id,)).fetchone()
    if row is None:
        return err_response(404, "Connection request not found.")
    if int(row["recipient_id"]) != int(current_user["id"]):
        return err_response(403, "Only the recipient can respond to this request.")

    action = str(body.get("action", "")).strip().lower()
    if action not in {"accept", "decline"}:
        return err_response(400, "Action must be 'accept' or 'decline'.")

    new_status = "accepted" if action == "accept" else "declined"
    conn.execute("UPDATE connections SET status = ? WHERE id = ?", (new_status, connection_id))
    if new_status == "accepted":
        create_notification(
            conn,
            int(row["requester_id"]),
            "connection",
            f"{current_user['full_name']} accepted your connection",
            "You can now message directly in VeriHire Messages.",
            "messages",
        )
    conn.commit()
    return ApiResponse(200, {"connection_id": connection_id, "status": new_status})


def handle_list_messages(
    conn: Any,
    current_user: Any | None,
    query: dict[str, list[str]],
) -> ApiResponse:
    """List direct messaging conversations and optional active thread messages."""
    if current_user is None:
        return err_response(401, "Please sign in to access messages.")

    uid = int(current_user["id"])
    peer_raw = (query.get("peer_id", [""])[0] or "").strip()
    active_peer_id = int(peer_raw) if peer_raw.isdigit() else None

    rows = conn.execute(
        """
        SELECT m.*,
               s.full_name AS sender_name, s.role AS sender_role, s.office_id AS sender_office_id, s.office_verified AS sender_verified,
               r.full_name AS recipient_name, r.role AS recipient_role, r.office_id AS recipient_office_id, r.office_verified AS recipient_verified,
               j.title AS job_title
        FROM messages m
        JOIN users s ON s.id = m.sender_id
        JOIN users r ON r.id = m.recipient_id
        LEFT JOIN jobs j ON j.id = m.job_id
        WHERE m.sender_id = ? OR m.recipient_id = ?
        ORDER BY m.id ASC
        """,
        (uid, uid),
    ).fetchall()

    threads_map: dict[int, dict[str, Any]] = {}
    active_messages: list[dict[str, Any]] = []

    for m in rows:
        is_sender = int(m["sender_id"]) == uid
        peer_id = int(m["recipient_id"]) if is_sender else int(m["sender_id"])
        peer_name = m["recipient_name"] if is_sender else m["sender_name"]
        peer_role = m["recipient_role"] if is_sender else m["sender_role"]
        peer_office_id = m["recipient_office_id"] if is_sender else m["sender_office_id"]
        peer_verified = bool(m["recipient_verified"] if is_sender else m["sender_verified"])

        if peer_id not in threads_map:
            threads_map[peer_id] = {
                "peer_id": peer_id,
                "peer_name": peer_name,
                "peer_role": peer_role,
                "peer_office_id": peer_office_id,
                "peer_verified": peer_verified,
                "last_message": m["body"],
                "last_at": m["created_at"],
                "unread_count": 0,
            }
        else:
            threads_map[peer_id]["last_message"] = m["body"]
            threads_map[peer_id]["last_at"] = m["created_at"]

        if not is_sender and not m["is_read"]:
            threads_map[peer_id]["unread_count"] += 1

        if active_peer_id == peer_id:
            active_messages.append(
                {
                    "id": m["id"],
                    "sender_id": m["sender_id"],
                    "sender_name": m["sender_name"],
                    "recipient_id": m["recipient_id"],
                    "job_id": m["job_id"],
                    "job_title": m["job_title"],
                    "body": m["body"],
                    "is_read": bool(m["is_read"]),
                    "created_at": m["created_at"],
                }
            )

    if active_peer_id is not None:
        conn.execute(
            "UPDATE messages SET is_read = 1 WHERE sender_id = ? AND recipient_id = ? AND is_read = 0",
            (active_peer_id, uid),
        )
        conn.commit()
        if active_peer_id in threads_map:
            threads_map[active_peer_id]["unread_count"] = 0

    conversations = sorted(threads_map.values(), key=lambda t: t["last_at"], reverse=True)
    return ApiResponse(200, {"conversations": conversations, "messages": active_messages, "active_peer_id": active_peer_id})


def handle_send_message(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    """Send a direct message to an applicant, HR recruiter, or connected peer."""
    if current_user is None:
        return err_response(401, "Please sign in to send messages.")

    try:
        recipient_id = int(body.get("recipient_id", 0))
    except (TypeError, ValueError):
        return err_response(400, "Valid recipient_id is required.")

    if recipient_id <= 0 or recipient_id == int(current_user["id"]):
        return err_response(400, "Invalid recipient.")

    recipient = conn.execute("SELECT id, full_name, role, company_id FROM users WHERE id = ?", (recipient_id,)).fetchone()
    if recipient is None:
        return err_response(404, "Recipient user not found.")

    msg_body, err = require_str(body, "body", "Message", 2000)
    if err:
        return err_response(400, err)

    job_id = body.get("job_id")
    if job_id is not None:
        try:
            job_id = int(job_id)
        except (TypeError, ValueError):
            job_id = None

    uid = int(current_user["id"])
    # Authorization: connected peers, existing thread, HR -> applicant, or applicant -> HR of applied job
    allowed = False
    is_connected = (
        conn.execute(
            """
            SELECT 1 FROM connections
            WHERE status = 'accepted'
              AND ((requester_id = ? AND recipient_id = ?) OR (requester_id = ? AND recipient_id = ?))
            """,
            (uid, recipient_id, recipient_id, uid),
        ).fetchone()
        is not None
    )
    if is_connected:
        allowed = True
    elif (
        conn.execute(
            "SELECT 1 FROM messages WHERE (sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?)",
            (uid, recipient_id, recipient_id, uid),
        ).fetchone()
        is not None
    ):
        allowed = True
    elif current_user["role"] == "hr" and current_user["office_verified"]:
        applied = conn.execute(
            """
            SELECT 1 FROM applications a
            JOIN jobs j ON j.id = a.job_id
            WHERE a.applicant_id = ? AND j.company_id = ?
            """,
            (recipient_id, current_user["company_id"]),
        ).fetchone()
        if applied is not None:
            allowed = True
    elif recipient["role"] == "hr":
        applied = conn.execute(
            """
            SELECT 1 FROM applications a
            JOIN jobs j ON j.id = a.job_id
            WHERE a.applicant_id = ? AND j.company_id = ?
            """,
            (uid, recipient["company_id"]),
        ).fetchone()
        if applied is not None:
            allowed = True

    if not allowed:
        return err_response(
            403,
            "You can message connected peers, applicants to your company's jobs, or HRs for jobs you applied to.",
        )

    now = utc_now_iso()
    mid = conn.insert_returning_id(
        "INSERT INTO messages (sender_id, recipient_id, job_id, body, is_read, created_at) VALUES (?, ?, ?, ?, 0, ?)",
        (uid, recipient_id, job_id, msg_body, now),
    )
    create_notification(
        conn,
        recipient_id,
        "message",
        f"New message from {current_user['full_name']}",
        (msg_body or "")[:120],
        "messages",
    )
    conn.commit()
    return ApiResponse(
        201,
        {
            "message": {
                "id": mid,
                "sender_id": uid,
                "recipient_id": recipient_id,
                "job_id": job_id,
                "body": msg_body,
                "created_at": now,
            }
        },
    )


def handle_list_notifications(conn: Any, current_user: Any | None) -> ApiResponse:
    """Return latest notifications and unread count for the signed-in user."""
    if current_user is None:
        return ApiResponse(200, {"notifications": [], "unread_count": 0})

    rows = conn.execute(
        "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 30",
        (current_user["id"],),
    ).fetchall()
    unread = sum(1 for r in rows if not r["is_read"])
    items = [
        {
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "body": r["body"],
            "link_view": r["link_view"],
            "is_read": bool(r["is_read"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return ApiResponse(200, {"notifications": items, "unread_count": unread})


def handle_mark_notifications_read(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    """Mark one or all notifications as read."""
    if current_user is None:
        return err_response(401, "Authentication required.")

    nid = body.get("id")
    if nid is not None:
        conn.execute(
            "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
            (int(nid), current_user["id"]),
        )
    else:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (current_user["id"],))
    conn.commit()
    return ApiResponse(200, {"ok": True})
