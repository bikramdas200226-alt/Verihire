# VeriHire — Verified Job Finding Mobile App & Website

A LinkedIn-style career & job-finding platform (responsive Website + installable Mobile PWA) featuring separate **Student / General Job Seeker** and **Verified HR Office ID** login portals, backed by genuine company registration and domain-verification checks.

## Key Features
- **Dual Account Portals**
  - **Student / General Login & Registration:** Tailored onboarding for university students (college, graduation year) and general professionals (current role, years of experience). One-click Easy Apply, job bookmarking, application status tracking, and community posting.
  - **HR Verified Office ID Login & Registration:** Rejects personal/free email providers (`gmail.com`, `yahoo.com`, `outlook.com`, etc.), enforces official corporate email-to-website domain matching, validates Employee/Office IDs (`NT-HR-1042`, etc.), requires 6-digit corporate OTP verification, and locks HR login behind **Corporate Email + Verified Office ID + Password**.
- **Genuine Company Information & Trust Audit**
  - Every company displays its **Legal Registration / CIN / EIN ID**, **Verified Domain Ownership**, **Headquarters**, **Company Size**, **Founded Year**, and **Verified HR Representatives**.
- **LinkedIn-Style Experience on Desktop & Mobile**
  - Desktop 3-column feed, split-pane job board, verified companies directory, and HR Studio.
  - Mobile-first bottom navigation bar, installable PWA (`manifest.json` + `sw.js`), plus a desktop **Mobile App View** toggle to preview the mobile app experience directly.

## Running Locally

```powershell
python app.py
```

Then open `http://127.0.0.1:8000` in your browser.

## Running Automated Tests

```powershell
python -m unittest discover -s tests -v
```

## Free Hosting Subdomain Deployment (Render)
This project includes `requirements.txt`, `Procfile`, and `render.yaml` so you can deploy immediately on a free `*.onrender.com` subdomain and swap in your own custom domain later:

1. Push the `verihire` folder to a GitHub repository.
2. In the [Render Dashboard](https://dashboard.render.com/), choose **New + → Blueprint** (or **Web Service**), connect your repository, and deploy (Render detects `render.yaml` automatically).
3. Your app will be live for free at `https://<your-service-name>.onrender.com` with HTTPS enabled.
4. **Switching domains later:** Go to your Render service **Settings → Custom Domains → Add Custom Domain** and add your `CNAME` / `A` DNS record at your domain registrar without changing any application code.

*(Note: On Render's free tier, the local SQLite file resets whenever the service redeploys or restarts; for permanent production data later, attach a persistent disk or switch `db.py` to PostgreSQL.)*

## Demo Accounts (Password for all: `Demo@1234`)
- **Student:** `aarav.student@university.edu`
- **General Professional:** `maya.lin@personalmail.org`
- **Verified HR (NovaTech Systems):** `priya.sharma@novatech.io` | Office ID: `NT-HR-1042`
- **Verified HR (GreenGrid Energy):** `marcus.chen@greengrid.org` | Office ID: `GG-HR-2088`
- **Verified HR (FinPulse Payments):** `elena.rostova@finpulse.co` | Office ID: `FP-HR-3310`
