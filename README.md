# VeriHire — Verified Job Finding Mobile App & Website

A LinkedIn-style career & job-finding platform (responsive Website + installable Mobile PWA) featuring separate **Student / General Job Seeker** and **Verified HR Office ID** login portals, backed by genuine company registration, DNS ownership checks, skill matching, direct HR messaging, and moderator auditing.

## Key Features
- **Dual Account Portals**
  - **Student / General Login & Registration:** Tailored onboarding for students and professionals, PDF resume upload (`POST /api/uploads`), skill match scoring (`?sort=match`), One-Click Easy Apply, saved jobs, and application status tracking with interview scheduling.
  - **HR Verified Office ID Login & Registration:** Blocks personal email providers (`gmail.com`, `yahoo.com`, `outlook.com`, etc.), enforces official corporate email-to-website domain matching, validates Employee/Office IDs (`NT-HR-1042`, etc.), requires 6-digit corporate OTP verification (via SMTP when configured, or local preview), supports DNS TXT domain checks, and locks HR login behind **Corporate Email + Verified Office ID + Password**.
- **Genuine Company Information, DNS Proof & Moderation**
  - Every company displays its **Legal Registration / CIN / EIN ID**, **Verified Domain & DNS TXT Ownership**, **Headquarters**, **Company Size**, **Founded Year**, **Registration Proof Document**, and **Verified HR Representatives**.
  - **Admin Moderation Queue:** Platform moderators (`admin@verihire.local`) can inspect company documents and approve or hold verification status.
- **LinkedIn-Style Network, Direct Messaging & Notifications**
  - **Community Feed:** Share updates, like, and comment with automatic notifications.
  - **Network & Alumni:** Filter members by role, send/accept connection requests, and follow verified companies for new-job notifications.
  - **Direct Career Messaging:** Chat directly with connected peers, applicants, and verified HRs.
  - **Notifications Bell:** Real-time unread count and click-through notifications for application decisions, interviews, messages, follows, and social interactions.
- **Desktop Website + Mobile App View (PWA)**
  - Responsive mobile bottom-tab navigation, installable PWA (`manifest.json` + `sw.js`), and a desktop **Mobile App View** toggle.

## Running Locally

```powershell
python app.py
```

Open `http://127.0.0.1:8000` in your browser.

## Optional Production Environment Variables
- `DATABASE_URL`: PostgreSQL connection string (`postgresql://...`) for persistent cloud storage (falls back to SQLite `verihire.db` when unset).
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`: Enable real corporate OTP email delivery (falls back to local dev preview when unset).
- `PORT`: Automatically read on Render / cloud hosts (binds `0.0.0.0`).

## Running Automated Tests

```powershell
python -m unittest discover -s tests -v
```

CI automatically runs this test suite via `.github/workflows/ci.yml` on pushes and pull requests to `main`.

## Demo Accounts (Password for all: `Demo@1234`)
- **Student:** `aarav.student@university.edu`
- **General Professional:** `maya.lin@personalmail.org`
- **Verified HR (NovaTech Systems):** `priya.sharma@novatech.io` | Office ID: `NT-HR-1042`
- **Verified HR (GreenGrid Energy):** `marcus.chen@greengrid.org` | Office ID: `GG-HR-2088`
- **Verified HR (FinPulse Payments):** `elena.rostova@finpulse.co` | Office ID: `FP-HR-3310`
- **Platform Moderator (Admin):** `admin@verihire.local`
