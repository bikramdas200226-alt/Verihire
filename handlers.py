"""REST API handlers, input validation, skill matching, and authorization rules for VeriHire."""

from __future__ import annotations

import json
import re
import secrets
from typing import Any

from api_common import (
    ApiResponse,
    create_notification,
    err_response,
    parse_skills,
    require_str,
    serialize_company,
    serialize_user,
)
from auth import (
    check_rate_limit,
    create_session,
    delete_session,
    domains_match,
    extract_email_domain,
    extract_session_token,
    extract_website_host,
    generate_otp,
    get_current_user,
    hash_password,
    is_corporate_email,
    is_valid_email,
    is_valid_office_id,
    record_failed_attempt,
    reset_rate_limit,
    verify_password,
)
from db import get_connection, utc_future_iso, utc_now_iso
from email_service import send_office_verification_email
from handlers_extra import (
    handle_admin_list_companies,
    handle_admin_review_company,
    handle_connection_request,
    handle_connection_respond,
    handle_list_messages,
    handle_list_notifications,
    handle_mark_notifications_read,
    handle_network,
    handle_send_message,
    handle_toggle_follow_company,
    handle_upload,
    handle_verify_dns,
)

VALID_JOB_TYPES = {"Full-time", "Internship", "Part-time", "Contract"}
VALID_WORK_MODES = {"Remote", "Hybrid", "Onsite"}
VALID_APP_STATUSES = {
    "Submitted",
    "Under Review",
    "Shortlisted",
    "Interview Scheduled",
    "Hired",
    "Rejected",
}
VALID_POST_TAGS = {"Career Update", "Hiring Announcement", "Recruiter Advice", "Student Milestone", "Tech Insight"}


def _slugify(text: str) -> str:
    """Create a URL-safe slug from company name."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "company"


def _compute_skill_match(job_skills: list[str], user_skills: list[str]) -> dict[str, Any]:
    """Compute matched skills and percentage overlap between candidate and job."""
    if not job_skills or not user_skills:
        return {"matched_skills": [], "match_percent": 0}
    user_map = {s.lower(): s for s in user_skills}
    matched = [js for js in job_skills if js.lower() in user_map]
    pct = round((len(matched) / len(job_skills)) * 100)
    return {"matched_skills": matched, "match_percent": pct}


def _serialize_job(
    row: Any,
    has_applied: bool = False,
    is_saved: bool = False,
    user_skills: list[str] | None = None,
) -> dict[str, Any]:
    """Convert a joined job + company + HR row into an API dictionary."""
    job_skills = parse_skills(row["skills"])
    match = _compute_skill_match(job_skills, user_skills or [])
    return {
        "id": row["id"],
        "company_id": row["company_id"],
        "title": row["title"],
        "department": row["department"],
        "job_type": row["job_type"],
        "work_mode": row["work_mode"],
        "location": row["location"],
        "salary_min": row["salary_min"],
        "salary_max": row["salary_max"],
        "currency": row["currency"],
        "experience_level": row["experience_level"],
        "skills": job_skills,
        "skill_match": match,
        "description": row["description"],
        "responsibilities": row["responsibilities"],
        "status": row["status"],
        "deadline": row["deadline"],
        "created_at": row["created_at"],
        "has_applied": has_applied,
        "is_saved": is_saved,
        "company": {
            "id": row["company_id"],
            "name": row["company_name"],
            "domain": row["company_domain"],
            "website": row["company_website"],
            "registration_id": row["company_registration_id"],
            "industry": row["company_industry"],
            "company_size": row["company_size"],
            "headquarters": row["company_headquarters"],
            "is_verified": bool(row["company_is_verified"]),
            "dns_verified": bool(row["company_dns_verified"]) if "company_dns_verified" in row.keys() else False,
            "logo_color": row["company_logo_color"],
        },
        "posted_by": {
            "id": row["hr_id"],
            "full_name": row["hr_name"],
            "designation": row["hr_designation"],
            "email": row["hr_email"],
            "office_id": row["hr_office_id"],
            "office_verified": bool(row["hr_office_verified"]),
        },
    }


def _get_user_company(conn: Any, user: Any | None) -> Any | None:
    if user is None or not user["company_id"]:
        return None
    return conn.execute("SELECT * FROM companies WHERE id = ?", (user["company_id"],)).fetchone()


def handle_api_request(
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: Any,
    body: dict[str, Any],
) -> ApiResponse:
    """Dispatch an incoming API request and return an ApiResponse."""
    conn = get_connection()
    try:
        current_user = get_current_user(conn, headers)

        # ---- Health ----
        if method == "GET" and path == "/api/health":
            return ApiResponse(200, {"status": "ok"})

        # ---- Auth ----
        if method == "GET" and path == "/api/auth/me":
            if current_user is None:
                return ApiResponse(200, {"user": None})
            company = _get_user_company(conn, current_user)
            return ApiResponse(200, {"user": serialize_user(current_user, company)})

        if method == "POST" and path == "/api/auth/register":
            return _handle_register(conn, body)

        if method == "POST" and path == "/api/auth/login":
            return _handle_login(conn, body)

        if method == "POST" and path == "/api/auth/verify-office":
            return _handle_verify_office(conn, current_user, body)

        if method == "POST" and path == "/api/auth/resend-office-code":
            return _handle_resend_office_code(conn, current_user)

        if method == "POST" and path == "/api/auth/logout":
            token = extract_session_token(headers)
            if token:
                delete_session(conn, token)
            return ApiResponse(200, {"ok": True}, clear_cookie=True)

        # ---- Profile & Uploads ----
        if method == "PUT" and path == "/api/profile":
            return _handle_update_profile(conn, current_user, body)

        if method == "POST" and path == "/api/uploads":
            return handle_upload(conn, current_user, body)

        # ---- Companies & DNS & Follow ----
        if method == "GET" and path == "/api/companies":
            return _handle_list_companies(conn, current_user, query)

        m_company_dns = re.fullmatch(r"/api/companies/(\d+)/verify-dns", path)
        if m_company_dns and method == "POST":
            return handle_verify_dns(conn, current_user, int(m_company_dns.group(1)))

        m_company_follow = re.fullmatch(r"/api/companies/(\d+)/follow", path)
        if m_company_follow and method == "POST":
            return handle_toggle_follow_company(conn, current_user, int(m_company_follow.group(1)))

        m_company = re.fullmatch(r"/api/companies/(\d+)", path)
        if m_company:
            company_id = int(m_company.group(1))
            if method == "GET":
                return _handle_get_company(conn, current_user, company_id)
            if method == "PUT":
                return _handle_update_company(conn, current_user, company_id, body)

        # ---- Admin Moderation ----
        if method == "GET" and path == "/api/admin/companies":
            return handle_admin_list_companies(conn, current_user)

        m_admin_comp = re.fullmatch(r"/api/admin/companies/(\d+)", path)
        if m_admin_comp and method == "PATCH":
            return handle_admin_review_company(conn, current_user, int(m_admin_comp.group(1)), body)

        # ---- Jobs ----
        if method == "GET" and path == "/api/jobs":
            return _handle_list_jobs(conn, current_user, query)
        if method == "POST" and path == "/api/jobs":
            return _handle_create_job(conn, current_user, body)

        m_job = re.fullmatch(r"/api/jobs/(\d+)", path)
        if m_job:
            job_id = int(m_job.group(1))
            if method == "GET":
                return _handle_get_job(conn, current_user, job_id)
            if method == "PATCH":
                return _handle_patch_job(conn, current_user, job_id, body)

        m_job_save = re.fullmatch(r"/api/jobs/(\d+)/save", path)
        if m_job_save and method == "POST":
            return _handle_toggle_save_job(conn, current_user, int(m_job_save.group(1)))

        if method == "GET" and path == "/api/saved-jobs":
            return _handle_list_saved_jobs(conn, current_user)

        m_job_apply = re.fullmatch(r"/api/jobs/(\d+)/apply", path)
        if m_job_apply and method == "POST":
            return _handle_apply_job(conn, current_user, int(m_job_apply.group(1)), body)

        # ---- Applications ----
        if method == "GET" and path == "/api/applications":
            return _handle_list_my_applications(conn, current_user)

        # ---- HR Studio ----
        if method == "GET" and path == "/api/hr/jobs":
            return _handle_hr_jobs(conn, current_user)

        m_hr_applicants = re.fullmatch(r"/api/hr/jobs/(\d+)/applicants", path)
        if m_hr_applicants and method == "GET":
            return _handle_hr_job_applicants(conn, current_user, int(m_hr_applicants.group(1)))

        m_hr_app = re.fullmatch(r"/api/hr/applications/(\d+)", path)
        if m_hr_app and method == "PATCH":
            return _handle_hr_update_application(conn, current_user, int(m_hr_app.group(1)), body)

        # ---- Feed Posts ----
        if method == "GET" and path == "/api/posts":
            return _handle_list_posts(conn, current_user)
        if method == "POST" and path == "/api/posts":
            return _handle_create_post(conn, current_user, body)

        m_post_like = re.fullmatch(r"/api/posts/(\d+)/like", path)
        if m_post_like and method == "POST":
            return _handle_toggle_post_like(conn, current_user, int(m_post_like.group(1)))

        m_post_comment = re.fullmatch(r"/api/posts/(\d+)/comments", path)
        if m_post_comment and method == "POST":
            return _handle_add_post_comment(conn, current_user, int(m_post_comment.group(1)), body)

        # ---- Network, Messages & Notifications ----
        if method == "GET" and path == "/api/network":
            return handle_network(conn, current_user, query)
        if method == "POST" and path == "/api/connections/request":
            return handle_connection_request(conn, current_user, body)

        m_conn_resp = re.fullmatch(r"/api/connections/(\d+)/respond", path)
        if m_conn_resp and method == "POST":
            return handle_connection_respond(conn, current_user, int(m_conn_resp.group(1)), body)

        if method == "GET" and path == "/api/messages":
            return handle_list_messages(conn, current_user, query)
        if method == "POST" and path == "/api/messages":
            return handle_send_message(conn, current_user, body)

        if method == "GET" and path == "/api/notifications":
            return handle_list_notifications(conn, current_user)
        if method == "POST" and path == "/api/notifications/read":
            return handle_mark_notifications_read(conn, current_user, body)

        return err_response(404, "API endpoint not found.")
    finally:
        conn.close()


def _handle_register(conn: Any, body: dict[str, Any]) -> ApiResponse:
    role = str(body.get("role", "")).strip().lower()
    if role not in {"student", "general", "hr"}:
        return err_response(400, "Account role must be 'student', 'general', or 'hr'.")

    full_name, err = require_str(body, "full_name", "Full name", 100)
    if err:
        return err_response(400, err)

    email = str(body.get("email", "")).strip().lower()
    if not is_valid_email(email):
        return err_response(400, "Please enter a valid email address.")

    password = str(body.get("password", ""))
    min_pw = 8 if role == "hr" else 6
    if len(password) < min_pw:
        return err_response(400, f"Password must be at least {min_pw} characters.")

    existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if existing:
        return err_response(409, "An account with this email already exists.")

    headline = str(body.get("headline", "")).strip()[:160]
    bio = str(body.get("bio", "")).strip()[:1000]
    location = str(body.get("location", "")).strip()[:120]
    skills = parse_skills(body.get("skills", []))
    institution_or_title = str(body.get("institution_or_title", "")).strip()[:120]
    resume_url = str(body.get("resume_url", "")).strip()[:300]
    now = utc_now_iso()

    if role in {"student", "general"}:
        if not institution_or_title:
            label = "University / College name" if role == "student" else "Current role or title"
            return err_response(400, f"{label} is required.")
        exp_years = 0
        grad_year = None
        if role == "student":
            raw_grad = body.get("graduation_year")
            if raw_grad not in (None, ""):
                try:
                    grad_year = int(raw_grad)
                    if grad_year < 1990 or grad_year > 2035:
                        return err_response(400, "Graduation year must be between 1990 and 2035.")
                except (TypeError, ValueError):
                    return err_response(400, "Graduation year must be a valid number.")
        else:
            raw_exp = body.get("experience_years", 0)
            try:
                exp_years = max(0, min(60, int(raw_exp or 0)))
            except (TypeError, ValueError):
                return err_response(400, "Experience years must be a valid number.")

        if not headline:
            headline = f"{'Student at ' if role == 'student' else ''}{institution_or_title}"

        user_id = conn.insert_returning_id(
            """
            INSERT INTO users (
                role, full_name, email, password_hash, headline, bio, location, skills,
                institution_or_title, experience_years, graduation_year, resume_url, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                role,
                full_name,
                email,
                hash_password(password),
                headline,
                bio,
                location,
                json.dumps(skills),
                institution_or_title,
                exp_years,
                grad_year,
                resume_url,
                now,
            ),
        )
        conn.commit()
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        token = create_session(conn, user_id)
        return ApiResponse(201, {"user": serialize_user(user_row)}, set_cookie_token=token)

    # ---- HR Registration ----
    ok_corp, corp_err = is_corporate_email(email)
    if not ok_corp:
        return err_response(400, corp_err)

    office_id, err = require_str(body, "office_id", "Official Office / Employee ID", 24)
    if err:
        return err_response(400, err)
    if not is_valid_office_id(office_id):
        return err_response(
            400,
            "Office ID must be 4-24 characters using letters, numbers, '-' or '_' (including at least one letter and one digit, e.g., AC-HR-2041).",
        )
    office_id = office_id.upper()

    if not institution_or_title:
        return err_response(400, "Official HR designation (e.g., Talent Acquisition Lead) is required.")

    company_name, err = require_str(body, "company_name", "Legal Company Name", 120)
    if err:
        return err_response(400, err)

    company_website, err = require_str(body, "company_website", "Official Company Website", 200)
    if err:
        return err_response(400, err)
    website_host = extract_website_host(company_website)
    email_domain = extract_email_domain(email)
    if not domains_match(email_domain, website_host):
        return err_response(
            400,
            f"Official HR email domain (@{email_domain}) must match the company's official website domain ({website_host or 'invalid'}).",
        )

    registration_id, err = require_str(body, "registration_id", "Company Registration / CIN / EIN ID", 60)
    if err:
        return err_response(400, err)

    industry, err = require_str(body, "industry", "Industry", 80)
    if err:
        return err_response(400, err)

    company_size, err = require_str(body, "company_size", "Company Size", 60)
    if err:
        return err_response(400, err)

    headquarters, err = require_str(body, "headquarters", "Company Headquarters", 120)
    if err:
        return err_response(400, err)

    about, err = require_str(body, "about", "Genuine Company Overview", 1200)
    if err:
        return err_response(400, err)

    try:
        founded_year = int(body.get("founded_year", 0))
        if founded_year < 1800 or founded_year > 2026:
            return err_response(400, "Founded year must be between 1800 and 2026.")
    except (TypeError, ValueError):
        return err_response(400, "Founded year must be a valid year.")

    normalized_website = company_website if company_website.startswith(("http://", "https://")) else f"https://{company_website}"

    existing_company = conn.execute("SELECT * FROM companies WHERE domain = ?", (website_host,)).fetchone()
    if existing_company is not None:
        company_id = int(existing_company["id"])
    else:
        base_slug = _slugify(company_name)
        slug = base_slug
        suffix = 2
        while conn.execute("SELECT id FROM companies WHERE slug = ?", (slug,)).fetchone() is not None:
            slug = f"{base_slug}-{suffix}"
            suffix += 1

        palette = ["#0a66c2", "#057642", "#5e35b1", "#b24020", "#0f766e"]
        color = palette[len(company_name) % len(palette)]
        dns_token = f"verihire-site-verify={secrets.token_hex(8)}"
        notes = (
            f"Pending Office OTP verification for domain {website_host} "
            f"and Corporate Registration {registration_id}."
        )
        company_id = conn.insert_returning_id(
            """
            INSERT INTO companies (
                name, slug, domain, website, registration_id, industry, company_size,
                founded_year, headquarters, about, is_verified, verification_notes, logo_color,
                dns_token, dns_verified, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 0, ?)
            """,
            (
                company_name,
                slug,
                website_host,
                normalized_website,
                registration_id,
                industry,
                company_size,
                founded_year,
                headquarters,
                about,
                notes,
                color,
                dns_token,
                now,
            ),
        )

    dup_office = conn.execute(
        "SELECT id FROM users WHERE company_id = ? AND UPPER(office_id) = ?",
        (company_id, office_id),
    ).fetchone()
    if dup_office:
        return err_response(409, f"Office ID {office_id} is already registered under this company.")

    otp = generate_otp()
    otp_expires = utc_future_iso(minutes=15)
    if not headline:
        headline = f"{institution_or_title} at {company_name}"

    user_id = conn.insert_returning_id(
        """
        INSERT INTO users (
            role, full_name, email, password_hash, headline, bio, location, skills,
            institution_or_title, experience_years, office_id, company_id, office_verified,
            verification_code, verification_expires_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
        """,
        (
            "hr",
            full_name,
            email,
            hash_password(password),
            headline,
            bio,
            location or headquarters,
            json.dumps(skills or ["Talent Acquisition", "Verified Hiring"]),
            institution_or_title,
            0,
            office_id,
            company_id,
            otp,
            otp_expires,
            now,
        ),
    )
    conn.commit()
    user_row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    company_row = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    token = create_session(conn, user_id)

    sent_smtp, email_msg = send_office_verification_email(
        recipient_email=email,
        hr_name=full_name or "HR Representative",
        office_id=office_id,
        company_name=company_name or website_host,
        otp_code=otp,
    )

    resp_payload: dict[str, Any] = {
        "user": serialize_user(user_row, company_row),
        "verification_required": True,
        "smtp_sent": sent_smtp,
        "message": email_msg if sent_smtp else f"6-digit verification code ready for {email}. Enter it to activate your Verified Office ID.",
    }
    if not sent_smtp:
        resp_payload["dev_verification_code"] = otp

    return ApiResponse(201, resp_payload, set_cookie_token=token)


def _handle_login(conn: Any, body: dict[str, Any]) -> ApiResponse:
    login_type = str(body.get("login_type", "candidate")).strip().lower()
    if login_type not in {"candidate", "hr"}:
        return err_response(400, "login_type must be 'candidate' or 'hr'.")

    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    if not email or not password:
        return err_response(400, "Email and password are required.")

    rate_key = f"login:{email}"
    allowed, rate_err = check_rate_limit(conn, rate_key)
    if not allowed:
        return err_response(429, rate_err)

    if login_type == "hr":
        ok_corp, corp_err = is_corporate_email(email)
        if not ok_corp:
            return err_response(400, corp_err)
        office_id = str(body.get("office_id", "")).strip().upper()
        if not office_id:
            return err_response(400, "Verified Office ID is required for HR login.")

    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if user is None or not verify_password(user["password_hash"], password):
        record_failed_attempt(conn, rate_key)
        return err_response(401, "Invalid email or password.")

    if login_type == "candidate" and user["role"] == "hr":
        return err_response(403, "This is an HR account. Please switch to the 'HR Verified Office ID' login tab.")

    if login_type == "hr":
        if user["role"] != "hr":
            return err_response(403, "This account is a Student/General account. Please use the 'Student / General' login tab.")
        if (user["office_id"] or "").upper() != office_id:
            record_failed_attempt(conn, rate_key)
            return err_response(401, "Office ID does not match the registered Office ID for this corporate account.")

    reset_rate_limit(conn, rate_key)
    token = create_session(conn, int(user["id"]))
    company = _get_user_company(conn, user)
    payload: dict[str, Any] = {"user": serialize_user(user, company)}
    if user["role"] == "hr" and not user["office_verified"] and user["verification_code"]:
        payload["verification_required"] = True
        payload["dev_verification_code"] = user["verification_code"]
    return ApiResponse(200, payload, set_cookie_token=token)


def _handle_verify_office(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "HR authentication required.")
    if current_user["office_verified"]:
        company = _get_user_company(conn, current_user)
        return ApiResponse(200, {"user": serialize_user(current_user, company), "already_verified": True})

    otp_key = f"otp:{current_user['id']}"
    allowed, rate_err = check_rate_limit(conn, otp_key)
    if not allowed:
        return err_response(429, rate_err)

    code = str(body.get("code", "")).strip()
    if not re.fullmatch(r"\d{6}", code):
        return err_response(400, "Please enter the 6-digit verification code.")

    if not current_user["verification_code"] or current_user["verification_code"] != code:
        record_failed_attempt(conn, otp_key)
        return err_response(400, "Invalid verification code. Please check your corporate inbox and try again.")

    if current_user["verification_expires_at"] and current_user["verification_expires_at"] < utc_now_iso():
        return err_response(400, "Verification code has expired. Please request a new code.")

    reset_rate_limit(conn, otp_key)
    conn.execute(
        """
        UPDATE users
        SET office_verified = 1, verification_code = NULL, verification_expires_at = NULL
        WHERE id = ?
        """,
        (current_user["id"],),
    )
    if current_user["company_id"]:
        comp = conn.execute("SELECT * FROM companies WHERE id = ?", (current_user["company_id"],)).fetchone()
        if comp is not None:
            notes = (
                f"Verified domain ownership ({comp['domain']}), corporate registration {comp['registration_id']}, "
                f"and verified HR Office ID ({current_user['office_id']})."
            )
            conn.execute(
                "UPDATE companies SET is_verified = 1, verification_notes = ? WHERE id = ?",
                (notes, comp["id"]),
            )
    conn.commit()
    updated_user = conn.execute("SELECT * FROM users WHERE id = ?", (current_user["id"],)).fetchone()
    company = _get_user_company(conn, updated_user)
    return ApiResponse(
        200,
        {
            "user": serialize_user(updated_user, company),
            "message": "Official Office ID verified! You can now publish verified jobs.",
        },
    )


def _handle_resend_office_code(conn: Any, current_user: Any | None) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "HR authentication required.")
    if current_user["office_verified"]:
        return err_response(400, "Your Office ID is already verified.")

    otp = generate_otp()
    conn.execute(
        "UPDATE users SET verification_code = ?, verification_expires_at = ? WHERE id = ?",
        (otp, utc_future_iso(minutes=15), current_user["id"]),
    )
    conn.commit()
    company = _get_user_company(conn, current_user)
    sent_smtp, msg = send_office_verification_email(
        recipient_email=current_user["email"],
        hr_name=current_user["full_name"],
        office_id=current_user["office_id"] or "",
        company_name=company["name"] if company else "",
        otp_code=otp,
    )
    payload: dict[str, Any] = {
        "smtp_sent": sent_smtp,
        "message": msg if sent_smtp else f"New 6-digit verification code sent to {current_user['email']}.",
    }
    if not sent_smtp:
        payload["dev_verification_code"] = otp
    return ApiResponse(200, payload)


def _handle_update_profile(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Authentication required.")

    full_name, err = require_str(body, "full_name", "Full name", 100)
    if err:
        return err_response(400, err)

    headline = str(body.get("headline", current_user["headline"])).strip()[:160]
    bio = str(body.get("bio", current_user["bio"])).strip()[:1000]
    location = str(body.get("location", current_user["location"])).strip()[:120]
    institution_or_title = str(body.get("institution_or_title", current_user["institution_or_title"])).strip()[:120]
    resume_url = str(body.get("resume_url", current_user["resume_url"])).strip()[:300]
    skills = parse_skills(body.get("skills", current_user["skills"]))

    exp_years = current_user["experience_years"]
    grad_year = current_user["graduation_year"]
    if current_user["role"] == "student" and "graduation_year" in body:
        raw_grad = body.get("graduation_year")
        if raw_grad in (None, ""):
            grad_year = None
        else:
            try:
                grad_year = int(raw_grad)
                if grad_year < 1990 or grad_year > 2035:
                    return err_response(400, "Graduation year must be between 1990 and 2035.")
            except (TypeError, ValueError):
                return err_response(400, "Graduation year must be a valid number.")
    elif current_user["role"] != "student" and "experience_years" in body:
        try:
            exp_years = max(0, min(60, int(body.get("experience_years") or 0)))
        except (TypeError, ValueError):
            return err_response(400, "Experience years must be a valid number.")

    conn.execute(
        """
        UPDATE users
        SET full_name = ?, headline = ?, bio = ?, location = ?, skills = ?,
            institution_or_title = ?, experience_years = ?, graduation_year = ?, resume_url = ?
        WHERE id = ?
        """,
        (
            full_name,
            headline,
            bio,
            location,
            json.dumps(skills),
            institution_or_title,
            exp_years,
            grad_year,
            resume_url,
            current_user["id"],
        ),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM users WHERE id = ?", (current_user["id"],)).fetchone()
    company = _get_user_company(conn, updated)
    return ApiResponse(200, {"user": serialize_user(updated, company)})


def _handle_list_companies(conn: Any, current_user: Any | None, query: dict[str, list[str]]) -> ApiResponse:
    q = (query.get("q", [""])[0] or "").strip().lower()
    rows = conn.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM jobs j WHERE j.company_id = c.id AND j.status = 'open') AS open_jobs_count,
               (SELECT COUNT(*) FROM users u WHERE u.company_id = c.id AND u.role = 'hr' AND u.office_verified = 1) AS verified_hrs_count,
               (SELECT COUNT(*) FROM company_follows cf WHERE cf.company_id = c.id) AS followers_count
        FROM companies c
        ORDER BY c.is_verified DESC, open_jobs_count DESC, c.name ASC
        """
    ).fetchall()

    followed_ids: set[int] = set()
    if current_user is not None:
        followed_ids = {
            int(r["company_id"])
            for r in conn.execute("SELECT company_id FROM company_follows WHERE user_id = ?", (current_user["id"],)).fetchall()
        }

    companies = []
    for r in rows:
        if q:
            haystack = f"{r['name']} {r['industry']} {r['headquarters']} {r['domain']} {r['registration_id']}".lower()
            if q not in haystack:
                continue
        item = serialize_company(r)
        item["open_jobs_count"] = r["open_jobs_count"]
        item["verified_hrs_count"] = r["verified_hrs_count"]
        item["followers_count"] = r["followers_count"]
        item["is_following"] = int(r["id"]) in followed_ids
        companies.append(item)

    return ApiResponse(200, {"companies": companies})


def _handle_get_company(conn: Any, current_user: Any | None, company_id: int) -> ApiResponse:
    comp = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    if comp is None:
        return err_response(404, "Company not found.")

    hr_rows = conn.execute(
        """
        SELECT id, full_name, email, institution_or_title, office_id, office_verified, location
        FROM users
        WHERE company_id = ? AND role = 'hr'
        ORDER BY office_verified DESC, id ASC
        """,
        (company_id,),
    ).fetchall()

    job_rows = conn.execute(
        """
        SELECT j.*,
               c.name AS company_name, c.domain AS company_domain, c.website AS company_website,
               c.registration_id AS company_registration_id, c.industry AS company_industry,
               c.company_size AS company_size, c.headquarters AS company_headquarters,
               c.is_verified AS company_is_verified, c.dns_verified AS company_dns_verified,
               c.logo_color AS company_logo_color,
               u.id AS hr_id, u.full_name AS hr_name, u.institution_or_title AS hr_designation,
               u.email AS hr_email, u.office_id AS hr_office_id, u.office_verified AS hr_office_verified
        FROM jobs j
        JOIN companies c ON c.id = j.company_id
        JOIN users u ON u.id = j.posted_by_user_id
        WHERE j.company_id = ? AND j.status = 'open'
        ORDER BY j.id DESC
        """,
        (company_id,),
    ).fetchall()

    followers_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM company_follows WHERE company_id = ?",
        (company_id,),
    ).fetchone()["cnt"]
    is_following = False
    if current_user is not None:
        is_following = (
            conn.execute(
                "SELECT 1 FROM company_follows WHERE user_id = ? AND company_id = ?",
                (current_user["id"], company_id),
            ).fetchone()
            is not None
        )

    user_skills = parse_skills(current_user["skills"]) if current_user is not None else []
    company_data = serialize_company(comp)
    company_data["followers_count"] = followers_count
    company_data["is_following"] = is_following
    company_data["verified_hr_contacts"] = [
        {
            "id": h["id"],
            "full_name": h["full_name"],
            "email": h["email"],
            "designation": h["institution_or_title"],
            "office_id": h["office_id"],
            "office_verified": bool(h["office_verified"]),
            "location": h["location"],
        }
        for h in hr_rows
    ]
    company_data["verification_checks"] = [
        {
            "label": "Corporate Email & Domain Match",
            "passed": bool(comp["is_verified"]),
            "detail": f"Official domain @{comp['domain']} matched against {comp['website']}",
        },
        {
            "label": "DNS TXT Ownership Record",
            "passed": bool(comp["dns_verified"]) if "dns_verified" in comp.keys() else False,
            "detail": (
                f"DNS TXT verified for {comp['domain']}"
                if ("dns_verified" in comp.keys() and comp["dns_verified"])
                else f"Pending TXT record: {comp['dns_token']}"
            ),
        },
        {
            "label": "Legal Entity Registration",
            "passed": bool(comp["registration_id"]),
            "detail": f"Registered ID: {comp['registration_id']}",
        },
        {
            "label": "Verified HR Office ID Active",
            "passed": any(bool(h["office_verified"]) for h in hr_rows),
            "detail": f"{sum(1 for h in hr_rows if h['office_verified'])} verified HR representative(s) on file",
        },
    ]
    company_data["open_jobs"] = [_serialize_job(j, user_skills=user_skills) for j in job_rows]
    return ApiResponse(200, {"company": company_data})


def _handle_update_company(conn: Any, current_user: Any | None, company_id: int, body: dict[str, Any]) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "Only HR accounts can update company information.")
    if not current_user["office_verified"]:
        return err_response(403, "Verify your Official Office ID before updating company details.")
    if current_user["company_id"] != company_id:
        return err_response(403, "You can only update your own company's profile.")

    comp = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    if comp is None:
        return err_response(404, "Company not found.")

    industry, err = require_str(body, "industry", "Industry", 80)
    if err:
        return err_response(400, err)
    company_size, err = require_str(body, "company_size", "Company Size", 60)
    if err:
        return err_response(400, err)
    headquarters, err = require_str(body, "headquarters", "Headquarters", 120)
    if err:
        return err_response(400, err)
    about, err = require_str(body, "about", "About Company", 1200)
    if err:
        return err_response(400, err)

    website = str(body.get("website", comp["website"])).strip()
    website_host = extract_website_host(website)
    if website_host != comp["domain"]:
        return err_response(400, f"Company website domain must remain {comp['domain']}.")
    normalized_website = website if website.startswith(("http://", "https://")) else f"https://{website}"

    conn.execute(
        """
        UPDATE companies
        SET industry = ?, company_size = ?, headquarters = ?, about = ?, website = ?
        WHERE id = ?
        """,
        (industry, company_size, headquarters, about, normalized_website, company_id),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    return ApiResponse(200, {"company": serialize_company(updated)})


def _handle_list_jobs(conn: Any, current_user: Any | None, query: dict[str, list[str]]) -> ApiResponse:
    q = (query.get("q", [""])[0] or "").strip().lower()
    job_type = (query.get("job_type", [""])[0] or "").strip()
    work_mode = (query.get("work_mode", [""])[0] or "").strip()
    company_id_raw = (query.get("company_id", [""])[0] or "").strip()
    status_filter = (query.get("status", ["open"])[0] or "open").strip().lower()
    sort_mode = (query.get("sort", ["newest"])[0] or "newest").strip().lower()

    sql = """
        SELECT j.*,
               c.name AS company_name, c.domain AS company_domain, c.website AS company_website,
               c.registration_id AS company_registration_id, c.industry AS company_industry,
               c.company_size AS company_size, c.headquarters AS company_headquarters,
               c.is_verified AS company_is_verified, c.dns_verified AS company_dns_verified,
               c.logo_color AS company_logo_color,
               u.id AS hr_id, u.full_name AS hr_name, u.institution_or_title AS hr_designation,
               u.email AS hr_email, u.office_id AS hr_office_id, u.office_verified AS hr_office_verified
        FROM jobs j
        JOIN companies c ON c.id = j.company_id
        JOIN users u ON u.id = j.posted_by_user_id
        WHERE 1=1
    """
    params: list[Any] = []
    if status_filter != "all":
        sql += " AND j.status = ?"
        params.append("open")
    if job_type and job_type != "All":
        sql += " AND j.job_type = ?"
        params.append(job_type)
    if work_mode and work_mode != "All":
        sql += " AND j.work_mode = ?"
        params.append(work_mode)
    if company_id_raw.isdigit():
        sql += " AND j.company_id = ?"
        params.append(int(company_id_raw))

    sql += " ORDER BY j.id DESC"
    rows = conn.execute(sql, params).fetchall()

    applied_ids: set[int] = set()
    saved_ids: set[int] = set()
    user_skills: list[str] = []
    if current_user is not None:
        user_skills = parse_skills(current_user["skills"])
        applied_rows = conn.execute("SELECT job_id FROM applications WHERE applicant_id = ?", (current_user["id"],)).fetchall()
        applied_ids = {int(r["job_id"]) for r in applied_rows}
        saved_rows = conn.execute("SELECT job_id FROM saved_jobs WHERE user_id = ?", (current_user["id"],)).fetchall()
        saved_ids = {int(r["job_id"]) for r in saved_rows}

    jobs = []
    for r in rows:
        if q:
            haystack = (
                f"{r['title']} {r['department']} {r['location']} {r['skills']} "
                f"{r['company_name']} {r['company_industry']} {r['description']}"
            ).lower()
            if q not in haystack:
                continue
        jid = int(r["id"])
        jobs.append(_serialize_job(r, has_applied=jid in applied_ids, is_saved=jid in saved_ids, user_skills=user_skills))

    if sort_mode == "match" and user_skills:
        jobs.sort(key=lambda item: (item["skill_match"]["match_percent"], item["id"]), reverse=True)

    return ApiResponse(200, {"jobs": jobs})


def _handle_get_job(conn: Any, current_user: Any | None, job_id: int) -> ApiResponse:
    row = conn.execute(
        """
        SELECT j.*,
               c.name AS company_name, c.domain AS company_domain, c.website AS company_website,
               c.registration_id AS company_registration_id, c.industry AS company_industry,
               c.company_size AS company_size, c.headquarters AS company_headquarters,
               c.is_verified AS company_is_verified, c.dns_verified AS company_dns_verified,
               c.logo_color AS company_logo_color,
               u.id AS hr_id, u.full_name AS hr_name, u.institution_or_title AS hr_designation,
               u.email AS hr_email, u.office_id AS hr_office_id, u.office_verified AS hr_office_verified
        FROM jobs j
        JOIN companies c ON c.id = j.company_id
        JOIN users u ON u.id = j.posted_by_user_id
        WHERE j.id = ?
        """,
        (job_id,),
    ).fetchone()
    if row is None:
        return err_response(404, "Job not found.")

    has_applied = False
    is_saved = False
    user_skills: list[str] = []
    if current_user is not None:
        user_skills = parse_skills(current_user["skills"])
        has_applied = (
            conn.execute(
                "SELECT 1 FROM applications WHERE job_id = ? AND applicant_id = ?",
                (job_id, current_user["id"]),
            ).fetchone()
            is not None
        )
        is_saved = (
            conn.execute(
                "SELECT 1 FROM saved_jobs WHERE job_id = ? AND user_id = ?",
                (job_id, current_user["id"]),
            ).fetchone()
            is not None
        )
    return ApiResponse(200, {"job": _serialize_job(row, has_applied=has_applied, is_saved=is_saved, user_skills=user_skills)})


def _handle_create_job(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "Only verified HR accounts can post job openings.")
    if not current_user["office_verified"]:
        return err_response(403, "Please verify your Official Office ID (6-digit corporate email code) before posting jobs.")
    if not current_user["company_id"]:
        return err_response(400, "No verified company associated with this HR account.")

    title, err = require_str(body, "title", "Job title", 120)
    if err:
        return err_response(400, err)
    department, err = require_str(body, "department", "Department", 80)
    if err:
        return err_response(400, err)
    location, err = require_str(body, "location", "Location", 120)
    if err:
        return err_response(400, err)
    description, err = require_str(body, "description", "Job description", 4000)
    if err:
        return err_response(400, err)

    job_type = str(body.get("job_type", "Full-time")).strip()
    if job_type not in VALID_JOB_TYPES:
        return err_response(400, f"Job type must be one of: {', '.join(sorted(VALID_JOB_TYPES))}.")

    work_mode = str(body.get("work_mode", "Hybrid")).strip()
    if work_mode not in VALID_WORK_MODES:
        return err_response(400, f"Work mode must be one of: {', '.join(sorted(VALID_WORK_MODES))}.")

    try:
        salary_min = int(body.get("salary_min", 0) or 0)
        salary_max = int(body.get("salary_max", 0) or 0)
    except (TypeError, ValueError):
        return err_response(400, "Salary range values must be integers.")

    if salary_min < 0 or salary_max < 0:
        return err_response(400, "Salary values cannot be negative.")
    if salary_max and salary_min > salary_max:
        return err_response(400, "Minimum salary cannot exceed maximum salary.")

    currency = str(body.get("currency", "USD")).strip().upper()[:6] or "USD"
    experience_level = str(body.get("experience_level", "Entry Level")).strip()[:60] or "Entry Level"
    skills = parse_skills(body.get("skills", []))
    responsibilities = str(body.get("responsibilities", "")).strip()[:2000]
    deadline = str(body.get("deadline", "")).strip()[:30]

    job_id = conn.insert_returning_id(
        """
        INSERT INTO jobs (
            company_id, posted_by_user_id, title, department, job_type, work_mode,
            location, salary_min, salary_max, currency, experience_level, skills,
            description, responsibilities, status, deadline, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
        """,
        (
            current_user["company_id"],
            current_user["id"],
            title,
            department,
            job_type,
            work_mode,
            location,
            salary_min,
            salary_max,
            currency,
            experience_level,
            json.dumps(skills),
            description,
            responsibilities,
            deadline,
            utc_now_iso(),
        ),
    )

    comp = conn.execute("SELECT name FROM companies WHERE id = ?", (current_user["company_id"],)).fetchone()
    followers = conn.execute(
        "SELECT user_id FROM company_follows WHERE company_id = ?",
        (current_user["company_id"],),
    ).fetchall()
    for f in followers:
        if int(f["user_id"]) != int(current_user["id"]):
            create_notification(
                conn,
                int(f["user_id"]),
                "job",
                f"New Verified Job at {comp['name'] if comp else 'Followed Company'}",
                f"{title} ({job_type} • {work_mode})",
                "jobs",
            )
    conn.commit()
    resp = _handle_get_job(conn, current_user, job_id)
    return ApiResponse(201, resp.payload)


def _handle_patch_job(conn: Any, current_user: Any | None, job_id: int, body: dict[str, Any]) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr" or not current_user["office_verified"]:
        return err_response(403, "Verified HR authentication required.")

    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        return err_response(404, "Job not found.")
    if job["company_id"] != current_user["company_id"]:
        return err_response(403, "You can only manage jobs belonging to your company.")

    new_status = str(body.get("status", job["status"])).strip().lower()
    if new_status not in {"open", "closed"}:
        return err_response(400, "Status must be 'open' or 'closed'.")

    conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (new_status, job_id))
    conn.commit()
    return _handle_get_job(conn, current_user, job_id)


def _handle_toggle_save_job(conn: Any, current_user: Any | None, job_id: int) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Please sign in to save jobs.")

    job = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        return err_response(404, "Job not found.")

    existing = conn.execute(
        "SELECT 1 FROM saved_jobs WHERE user_id = ? AND job_id = ?",
        (current_user["id"], job_id),
    ).fetchone()
    if existing:
        conn.execute("DELETE FROM saved_jobs WHERE user_id = ? AND job_id = ?", (current_user["id"], job_id))
        saved = False
    else:
        conn.execute(
            "INSERT INTO saved_jobs (user_id, job_id, created_at) VALUES (?, ?, ?)",
            (current_user["id"], job_id, utc_now_iso()),
        )
        saved = True
    conn.commit()
    return ApiResponse(200, {"job_id": job_id, "is_saved": saved})


def _handle_list_saved_jobs(conn: Any, current_user: Any | None) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Authentication required.")

    rows = conn.execute(
        """
        SELECT j.*,
               c.name AS company_name, c.domain AS company_domain, c.website AS company_website,
               c.registration_id AS company_registration_id, c.industry AS company_industry,
               c.company_size AS company_size, c.headquarters AS company_headquarters,
               c.is_verified AS company_is_verified, c.dns_verified AS company_dns_verified,
               c.logo_color AS company_logo_color,
               u.id AS hr_id, u.full_name AS hr_name, u.institution_or_title AS hr_designation,
               u.email AS hr_email, u.office_id AS hr_office_id, u.office_verified AS hr_office_verified
        FROM saved_jobs s
        JOIN jobs j ON j.id = s.job_id
        JOIN companies c ON c.id = j.company_id
        JOIN users u ON u.id = j.posted_by_user_id
        WHERE s.user_id = ?
        ORDER BY s.created_at DESC
        """,
        (current_user["id"],),
    ).fetchall()

    user_skills = parse_skills(current_user["skills"])
    applied_ids = {
        int(r["job_id"])
        for r in conn.execute("SELECT job_id FROM applications WHERE applicant_id = ?", (current_user["id"],)).fetchall()
    }
    return ApiResponse(
        200,
        {"jobs": [_serialize_job(r, has_applied=int(r["id"]) in applied_ids, is_saved=True, user_skills=user_skills) for r in rows]},
    )


def _handle_apply_job(conn: Any, current_user: Any | None, job_id: int, body: dict[str, Any]) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Please sign in as a Student or General user to apply.")
    if current_user["role"] == "hr":
        return err_response(403, "HR accounts cannot apply to jobs. Switch to a Student or General account to apply.")

    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        return err_response(404, "Job not found.")
    if job["status"] != "open":
        return err_response(400, "This job listing is closed and no longer accepting applications.")

    dup = conn.execute(
        "SELECT id FROM applications WHERE job_id = ? AND applicant_id = ?",
        (job_id, current_user["id"]),
    ).fetchone()
    if dup:
        return err_response(409, "You have already applied to this position.")

    cover_note = str(body.get("cover_note", "")).strip()[:1500]
    now = utc_now_iso()
    app_id = conn.insert_returning_id(
        """
        INSERT INTO applications (job_id, applicant_id, cover_note, status, hr_note, interview_at, interview_link, created_at, updated_at)
        VALUES (?, ?, ?, 'Submitted', '', '', '', ?, ?)
        """,
        (job_id, current_user["id"], cover_note, now, now),
    )
    create_notification(
        conn,
        int(job["posted_by_user_id"]),
        "application",
        f"New Applicant for {job['title']}",
        f"{current_user['full_name']} applied to {job['title']}.",
        "workspace",
    )
    conn.commit()
    return ApiResponse(
        201,
        {
            "application": {
                "id": app_id,
                "job_id": job_id,
                "status": "Submitted",
                "cover_note": cover_note,
                "created_at": now,
            },
            "message": "Application submitted directly to the verified HR team!",
        },
    )


def _handle_list_my_applications(conn: Any, current_user: Any | None) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Authentication required.")
    if current_user["role"] == "hr":
        return err_response(403, "Use the HR Studio to manage job applicants.")

    rows = conn.execute(
        """
        SELECT a.*, j.title AS job_title, j.job_type, j.work_mode, j.location AS job_location,
               j.posted_by_user_id AS hr_user_id,
               c.id AS company_id, c.name AS company_name, c.logo_color AS company_logo_color,
               c.is_verified AS company_is_verified, c.domain AS company_domain
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        JOIN companies c ON c.id = j.company_id
        WHERE a.applicant_id = ?
        ORDER BY a.updated_at DESC, a.id DESC
        """,
        (current_user["id"],),
    ).fetchall()

    apps = [
        {
            "id": r["id"],
            "job_id": r["job_id"],
            "job_title": r["job_title"],
            "job_type": r["job_type"],
            "work_mode": r["work_mode"],
            "job_location": r["job_location"],
            "hr_user_id": r["hr_user_id"],
            "company_id": r["company_id"],
            "company_name": r["company_name"],
            "company_domain": r["company_domain"],
            "company_logo_color": r["company_logo_color"],
            "company_is_verified": bool(r["company_is_verified"]),
            "cover_note": r["cover_note"],
            "status": r["status"],
            "hr_note": r["hr_note"],
            "interview_at": r["interview_at"] if "interview_at" in r.keys() else "",
            "interview_link": r["interview_link"] if "interview_link" in r.keys() else "",
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]
    return ApiResponse(200, {"applications": apps})


def _handle_hr_jobs(conn: Any, current_user: Any | None) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "HR authentication required.")

    rows = conn.execute(
        """
        SELECT j.*,
               c.name AS company_name, c.domain AS company_domain, c.website AS company_website,
               c.registration_id AS company_registration_id, c.industry AS company_industry,
               c.company_size AS company_size, c.headquarters AS company_headquarters,
               c.is_verified AS company_is_verified, c.dns_verified AS company_dns_verified,
               c.logo_color AS company_logo_color,
               u.id AS hr_id, u.full_name AS hr_name, u.institution_or_title AS hr_designation,
               u.email AS hr_email, u.office_id AS hr_office_id, u.office_verified AS hr_office_verified,
               (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS applicant_count
        FROM jobs j
        JOIN companies c ON c.id = j.company_id
        JOIN users u ON u.id = j.posted_by_user_id
        WHERE j.company_id = ?
        ORDER BY j.id DESC
        """,
        (current_user["company_id"],),
    ).fetchall()

    jobs = []
    for r in rows:
        item = _serialize_job(r)
        item["applicant_count"] = r["applicant_count"]
        jobs.append(item)
    return ApiResponse(200, {"jobs": jobs})


def _handle_hr_job_applicants(conn: Any, current_user: Any | None, job_id: int) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr":
        return err_response(403, "HR authentication required.")

    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        return err_response(404, "Job not found.")
    if job["company_id"] != current_user["company_id"]:
        return err_response(403, "You can only view applicants for your own company's jobs.")

    job_skills = parse_skills(job["skills"])
    rows = conn.execute(
        """
        SELECT a.*, u.full_name, u.email, u.role AS applicant_role, u.headline,
               u.institution_or_title, u.experience_years, u.graduation_year,
               u.skills, u.location, u.resume_url
        FROM applications a
        JOIN users u ON u.id = a.applicant_id
        WHERE a.job_id = ?
        ORDER BY a.id DESC
        """,
        (job_id,),
    ).fetchall()

    applicants = []
    for r in rows:
        cand_skills = parse_skills(r["skills"])
        applicants.append(
            {
                "application_id": r["id"],
                "job_id": r["job_id"],
                "status": r["status"],
                "cover_note": r["cover_note"],
                "hr_note": r["hr_note"],
                "interview_at": r["interview_at"] if "interview_at" in r.keys() else "",
                "interview_link": r["interview_link"] if "interview_link" in r.keys() else "",
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "skill_match": _compute_skill_match(job_skills, cand_skills),
                "applicant": {
                    "id": r["applicant_id"],
                    "full_name": r["full_name"],
                    "email": r["email"],
                    "role": r["applicant_role"],
                    "headline": r["headline"],
                    "institution_or_title": r["institution_or_title"],
                    "experience_years": r["experience_years"],
                    "graduation_year": r["graduation_year"],
                    "skills": cand_skills,
                    "location": r["location"],
                    "resume_url": r["resume_url"],
                },
            }
        )
    return ApiResponse(200, {"job_id": job_id, "job_title": job["title"], "applicants": applicants})


def _handle_hr_update_application(
    conn: Any,
    current_user: Any | None,
    application_id: int,
    body: dict[str, Any],
) -> ApiResponse:
    if current_user is None or current_user["role"] != "hr" or not current_user["office_verified"]:
        return err_response(403, "Verified HR authentication required.")

    row = conn.execute(
        """
        SELECT a.*, j.company_id, j.title AS job_title
        FROM applications a
        JOIN jobs j ON j.id = a.job_id
        WHERE a.id = ?
        """,
        (application_id,),
    ).fetchone()
    if row is None:
        return err_response(404, "Application not found.")
    if row["company_id"] != current_user["company_id"]:
        return err_response(403, "You can only update applications for your company's jobs.")

    new_status = str(body.get("status", row["status"])).strip()
    if new_status not in VALID_APP_STATUSES:
        return err_response(400, f"Status must be one of: {', '.join(sorted(VALID_APP_STATUSES))}.")

    hr_note = str(body.get("hr_note", row["hr_note"])).strip()[:500]
    interview_at = str(body.get("interview_at", row["interview_at"] if "interview_at" in row.keys() else "")).strip()[:80]
    interview_link = str(body.get("interview_link", row["interview_link"] if "interview_link" in row.keys() else "")).strip()[:300]
    now = utc_now_iso()

    conn.execute(
        """
        UPDATE applications
        SET status = ?, hr_note = ?, interview_at = ?, interview_link = ?, updated_at = ?
        WHERE id = ?
        """,
        (new_status, hr_note, interview_at, interview_link, now, application_id),
    )

    notif_body = f"Your application for {row['job_title']} is now '{new_status}'."
    if interview_at:
        notif_body += f" Interview: {interview_at}."
    create_notification(
        conn,
        int(row["applicant_id"]),
        "application",
        f"Application Update: {new_status}",
        notif_body,
        "workspace",
    )
    conn.commit()
    return ApiResponse(
        200,
        {
            "application": {
                "id": application_id,
                "status": new_status,
                "hr_note": hr_note,
                "interview_at": interview_at,
                "interview_link": interview_link,
                "updated_at": now,
            }
        },
    )


def _handle_list_posts(conn: Any, current_user: Any | None) -> ApiResponse:
    rows = conn.execute(
        """
        SELECT p.*, u.full_name AS author_name, u.role AS author_role, u.headline AS author_headline,
               u.office_verified AS author_office_verified, u.office_id AS author_office_id,
               c.name AS company_name, c.is_verified AS company_is_verified,
               (SELECT COUNT(*) FROM post_likes pl WHERE pl.post_id = p.id) AS likes_count
        FROM posts p
        JOIN users u ON u.id = p.author_id
        LEFT JOIN companies c ON c.id = u.company_id
        ORDER BY p.id DESC
        """
    ).fetchall()

    liked_ids: set[int] = set()
    if current_user is not None:
        liked_ids = {
            int(r["post_id"])
            for r in conn.execute("SELECT post_id FROM post_likes WHERE user_id = ?", (current_user["id"],)).fetchall()
        }

    comment_rows = conn.execute(
        """
        SELECT pc.*, u.full_name AS author_name, u.role AS author_role, u.office_verified AS author_office_verified
        FROM post_comments pc
        JOIN users u ON u.id = pc.author_id
        ORDER BY pc.id ASC
        """
    ).fetchall()
    comments_by_post: dict[int, list[dict[str, Any]]] = {}
    for c in comment_rows:
        comments_by_post.setdefault(int(c["post_id"]), []).append(
            {
                "id": c["id"],
                "author_name": c["author_name"],
                "author_role": c["author_role"],
                "author_office_verified": bool(c["author_office_verified"]),
                "content": c["content"],
                "created_at": c["created_at"],
            }
        )

    posts = [
        {
            "id": r["id"],
            "content": r["content"],
            "tag": r["tag"],
            "created_at": r["created_at"],
            "likes_count": r["likes_count"],
            "liked_by_me": int(r["id"]) in liked_ids,
            "comments": comments_by_post.get(int(r["id"]), []),
            "author": {
                "id": r["author_id"],
                "full_name": r["author_name"],
                "role": r["author_role"],
                "headline": r["author_headline"],
                "office_verified": bool(r["author_office_verified"]),
                "office_id": r["author_office_id"],
                "company_name": r["company_name"],
                "company_is_verified": bool(r["company_is_verified"]) if r["company_is_verified"] is not None else False,
            },
        }
        for r in rows
    ]
    return ApiResponse(200, {"posts": posts})


def _handle_create_post(conn: Any, current_user: Any | None, body: dict[str, Any]) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Please sign in to share a post.")

    content, err = require_str(body, "content", "Post content", 1500)
    if err:
        return err_response(400, err)

    tag = str(body.get("tag", "Career Update")).strip()
    if tag not in VALID_POST_TAGS:
        tag = "Career Update"

    post_id = conn.insert_returning_id(
        "INSERT INTO posts (author_id, content, tag, created_at) VALUES (?, ?, ?, ?)",
        (current_user["id"], content, tag, utc_now_iso()),
    )
    conn.commit()
    return ApiResponse(201, {"post_id": post_id})


def _handle_toggle_post_like(conn: Any, current_user: Any | None, post_id: int) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Please sign in to like posts.")
    post_row = conn.execute("SELECT id, author_id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post_row is None:
        return err_response(404, "Post not found.")

    existing = conn.execute(
        "SELECT 1 FROM post_likes WHERE post_id = ? AND user_id = ?",
        (post_id, current_user["id"]),
    ).fetchone()
    if existing:
        conn.execute("DELETE FROM post_likes WHERE post_id = ? AND user_id = ?", (post_id, current_user["id"]))
        liked = False
    else:
        conn.execute(
            "INSERT INTO post_likes (post_id, user_id, created_at) VALUES (?, ?, ?)",
            (post_id, current_user["id"], utc_now_iso()),
        )
        liked = True
        if int(post_row["author_id"]) != int(current_user["id"]):
            create_notification(
                conn,
                int(post_row["author_id"]),
                "social",
                f"{current_user['full_name']} liked your post",
                "View the discussion in your Feed.",
                "feed",
            )
    conn.commit()
    cnt = conn.execute("SELECT COUNT(*) AS cnt FROM post_likes WHERE post_id = ?", (post_id,)).fetchone()["cnt"]
    return ApiResponse(200, {"post_id": post_id, "liked": liked, "likes_count": cnt})


def _handle_add_post_comment(conn: Any, current_user: Any | None, post_id: int, body: dict[str, Any]) -> ApiResponse:
    if current_user is None:
        return err_response(401, "Please sign in to comment.")
    post_row = conn.execute("SELECT id, author_id FROM posts WHERE id = ?", (post_id,)).fetchone()
    if post_row is None:
        return err_response(404, "Post not found.")

    content, err = require_str(body, "content", "Comment", 500)
    if err:
        return err_response(400, err)

    now = utc_now_iso()
    cid = conn.insert_returning_id(
        "INSERT INTO post_comments (post_id, author_id, content, created_at) VALUES (?, ?, ?, ?)",
        (post_id, current_user["id"], content, now),
    )
    if int(post_row["author_id"]) != int(current_user["id"]):
        create_notification(
            conn,
            int(post_row["author_id"]),
            "social",
            f"{current_user['full_name']} commented on your post",
            (content or "")[:120],
            "feed",
        )
    conn.commit()
    return ApiResponse(
        201,
        {
            "comment": {
                "id": cid,
                "author_name": current_user["full_name"],
                "author_role": current_user["role"],
                "author_office_verified": bool(current_user["office_verified"]),
                "content": content,
                "created_at": now,
            }
        },
    )
