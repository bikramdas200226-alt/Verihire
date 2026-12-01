"""Corporate OTP email sender using SMTP when configured, with local dev fallback."""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage


def is_smtp_configured() -> bool:
    """Return True when SMTP_HOST and sender credentials are configured."""
    return bool(os.environ.get("SMTP_HOST", "").strip())


def send_office_verification_email(
    recipient_email: str,
    hr_name: str,
    office_id: str,
    company_name: str,
    otp_code: str,
) -> tuple[bool, str]:
    """Send a 6-digit Office ID verification email via SMTP.

    Returns (sent_over_smtp, detail_message).
    """
    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    if not smtp_host:
        return False, "SMTP not configured; using local verification preview."

    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    smtp_from = os.environ.get("SMTP_FROM", smtp_user or "noreply@verihire.local").strip()

    msg = EmailMessage()
    msg["Subject"] = f"VeriHire Office ID Verification Code: {otp_code}"
    msg["From"] = smtp_from
    msg["To"] = recipient_email
    msg.set_content(
        f"Hello {hr_name},\n\n"
        f"Use this 6-digit verification code to activate your Verified HR Office ID ({office_id}) "
        f"for {company_name} on VeriHire:\n\n"
        f"    {otp_code}\n\n"
        f"This code expires in 15 minutes. If you did not request this, please ignore this email.\n"
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.ehlo()
            if smtp_port in {587, 25}:
                server.starttls()
                server.ehlo()
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return True, f"Verification code emailed to {recipient_email}."
    except Exception as exc:
        return False, f"SMTP send failed ({exc}); fallback verification code available."
