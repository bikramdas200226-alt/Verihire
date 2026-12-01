"""SQLite database setup, connection management, and realistic seed data for VeriHire."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "verihire.db"
_ph = PasswordHasher()


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def utc_future_iso(days: int = 0, minutes: int = 0) -> str:
    """Return a future UTC timestamp as an ISO-8601 string."""
    dt = datetime.now(timezone.utc) + timedelta(days=days, minutes=minutes)
    return dt.replace(microsecond=0).isoformat()


def get_db_path() -> Path:
    """Resolve the active SQLite database path (supports test overrides via env)."""
    override = os.environ.get("VERIHIRE_DB_PATH")
    return Path(override) if override else DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys and Row factory."""
    path = db_path or get_db_path()
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    domain TEXT NOT NULL UNIQUE,
    website TEXT NOT NULL,
    registration_id TEXT NOT NULL,
    industry TEXT NOT NULL,
    company_size TEXT NOT NULL,
    founded_year INTEGER NOT NULL,
    headquarters TEXT NOT NULL,
    about TEXT NOT NULL,
    is_verified INTEGER NOT NULL DEFAULT 0,
    verification_notes TEXT NOT NULL DEFAULT '',
    logo_color TEXT NOT NULL DEFAULT '#0a66c2',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK(role IN ('student', 'general', 'hr')),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    headline TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '[]',
    institution_or_title TEXT NOT NULL DEFAULT '',
    experience_years INTEGER NOT NULL DEFAULT 0,
    graduation_year INTEGER,
    resume_url TEXT NOT NULL DEFAULT '',
    office_id TEXT,
    company_id INTEGER REFERENCES companies(id) ON DELETE SET NULL,
    office_verified INTEGER NOT NULL DEFAULT 0,
    verification_code TEXT,
    verification_expires_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    posted_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    department TEXT NOT NULL,
    job_type TEXT NOT NULL CHECK(job_type IN ('Full-time', 'Internship', 'Part-time', 'Contract')),
    work_mode TEXT NOT NULL CHECK(work_mode IN ('Remote', 'Hybrid', 'Onsite')),
    location TEXT NOT NULL,
    salary_min INTEGER NOT NULL DEFAULT 0,
    salary_max INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'USD',
    experience_level TEXT NOT NULL DEFAULT 'Entry Level',
    skills TEXT NOT NULL DEFAULT '[]',
    description TEXT NOT NULL,
    responsibilities TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'closed')),
    deadline TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    applicant_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cover_note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Submitted'
        CHECK(status IN ('Submitted', 'Under Review', 'Shortlisted', 'Interview Scheduled', 'Hired', 'Rejected')),
    hr_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(job_id, applicant_id)
);

CREATE TABLE IF NOT EXISTS saved_jobs (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, job_id)
);

CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    tag TEXT NOT NULL DEFAULT 'Career Update',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS post_likes (
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (post_id, user_id)
);

CREATE TABLE IF NOT EXISTS post_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def init_db(db_path: Path | None = None, seed: bool = True) -> None:
    """Create tables if missing and optionally seed initial verified data."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        if seed:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM companies").fetchone()
            if row["cnt"] == 0:
                _seed_data(conn)
    finally:
        conn.close()


def _seed_data(conn: sqlite3.Connection) -> None:
    """Insert verified companies, HR accounts, student/general demo accounts, jobs, and posts."""
    now = utc_now_iso()

    companies = [
        (
            "NovaTech Systems Inc.",
            "novatech-systems",
            "novatech.io",
            "https://novatech.io",
            "CIN-U72900KA2019PTC128491",
            "Cloud Infrastructure & AI",
            "500-1,000 employees",
            2019,
            "Bengaluru, India & San Francisco, CA",
            (
                "NovaTech Systems builds enterprise cloud observability and developer automation platforms "
                "trusted by 1,400+ engineering teams worldwide. Every role includes transparent compensation, "
                "mentorship, and verified direct-HR hiring."
            ),
            1,
            "Verified domain ownership (novatech.io), valid corporate registration CIN-U72900KA2019PTC128491, and active HR Office ID.",
            "#0a66c2",
            now,
        ),
        (
            "GreenGrid Energy Labs",
            "greengrid-energy",
            "greengrid.org",
            "https://greengrid.org",
            "EIN-84-2910482",
            "CleanTech & Smart Grid",
            "201-500 employees",
            2020,
            "Austin, TX",
            (
                "GreenGrid Energy Labs designs real-time battery telemetry and renewable microgrid forecasting "
                "software to accelerate clean energy adoption across municipal utilities."
            ),
            1,
            "Verified domain ownership (greengrid.org), valid EIN-84-2910482, and verified Talent Operations Office ID.",
            "#057642",
            now,
        ),
        (
            "FinPulse Payments Ltd.",
            "finpulse-payments",
            "finpulse.co",
            "https://finpulse.co",
            "REG-UK-11940284",
            "FinTech & Digital Banking",
            "1,001-5,000 employees",
            2018,
            "London, UK & Remote",
            (
                "FinPulse powers instant cross-border settlement APIs and fraud-prevention pipelines "
                "for modern B2B marketplaces with SOC2 Type II compliance."
            ),
            1,
            "Verified domain ownership (finpulse.co), UK Companies House REG-UK-11940284, and verified HR Office ID.",
            "#5e35b1",
            now,
        ),
    ]

    company_ids: list[int] = []
    for c in companies:
        cur = conn.execute(
            """
            INSERT INTO companies (
                name, slug, domain, website, registration_id, industry, company_size,
                founded_year, headquarters, about, is_verified, verification_notes, logo_color, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            c,
        )
        company_ids.append(int(cur.lastrowid))

    demo_password_hash = _ph.hash("Demo@1234")

    users: list[tuple[Any, ...]] = [
        # Verified HR users
        (
            "hr",
            "Priya Sharma",
            "priya.sharma@novatech.io",
            demo_password_hash,
            "Lead Technical Recruiter at NovaTech Systems",
            "Hiring software engineers, cloud interns, and product builders through verified direct channels.",
            "Bengaluru, India",
            json.dumps(["Technical Recruiting", "University Hiring", "Talent Strategy"]),
            "Lead Technical Recruiter",
            6,
            None,
            "",
            "NT-HR-1042",
            company_ids[0],
            1,
            None,
            None,
            now,
        ),
        (
            "hr",
            "Marcus Chen",
            "marcus.chen@greengrid.org",
            demo_password_hash,
            "Head of People Operations at GreenGrid Energy Labs",
            "Connecting mission-driven engineers and students with clean energy careers.",
            "Austin, TX",
            json.dumps(["People Ops", "Campus Recruiting", "CleanTech"]),
            "Head of People Operations",
            8,
            None,
            "",
            "GG-HR-2088",
            company_ids[1],
            1,
            None,
            None,
            now,
        ),
        (
            "hr",
            "Elena Rostova",
            "elena.rostova@finpulse.co",
            demo_password_hash,
            "Senior Talent Partner at FinPulse Payments",
            "Building high-trust engineering and data science teams across London and remote hubs.",
            "London, UK",
            json.dumps(["FinTech Hiring", "Backend Engineering", "Compliance"]),
            "Senior Talent Partner",
            5,
            None,
            "",
            "FP-HR-3310",
            company_ids[2],
            1,
            None,
            None,
            now,
        ),
        # Student demo user
        (
            "student",
            "Aarav Mehta",
            "aarav.student@university.edu",
            demo_password_hash,
            "Final-Year B.Tech CS Student | Python, React & Cloud",
            "Computer Science undergraduate passionate about distributed systems, full-stack web apps, and clean APIs.",
            "Bengaluru, India",
            json.dumps(["Python", "JavaScript", "SQL", "REST APIs", "Docker"]),
            "National Institute of Technology",
            1,
            2027,
            "https://portfolio.example.com/aarav",
            None,
            None,
            0,
            None,
            None,
            now,
        ),
        # General professional demo user
        (
            "general",
            "Maya Lin",
            "maya.lin@personalmail.org",
            demo_password_hash,
            "Full-Stack Engineer | 3+ Years Building SaaS Products",
            "Product-minded software engineer experienced in backend APIs, PostgreSQL/SQLite, and responsive web UIs.",
            "Austin, TX",
            json.dumps(["Python", "TypeScript", "System Design", "SQL", "AWS"]),
            "Software Engineer II",
            3,
            None,
            "https://portfolio.example.com/mayalin",
            None,
            None,
            0,
            None,
            None,
            now,
        ),
    ]

    user_ids: list[int] = []
    for u in users:
        cur = conn.execute(
            """
            INSERT INTO users (
                role, full_name, email, password_hash, headline, bio, location, skills,
                institution_or_title, experience_years, graduation_year, resume_url,
                office_id, company_id, office_verified, verification_code, verification_expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            u,
        )
        user_ids.append(int(cur.lastrowid))

    hr_novatech, hr_greengrid, hr_finpulse, student_id, general_id = user_ids

    jobs = [
        (
            company_ids[0],
            hr_novatech,
            "Software Engineering Intern (Summer 2027)",
            "Platform Engineering",
            "Internship",
            "Hybrid",
            "Bengaluru, India",
            36000,
            48000,
            "USD",
            "Student / Intern",
            json.dumps(["Python", "SQL", "REST APIs", "Git"]),
            (
                "Join NovaTech's Core Platform team for a 12-week paid internship building telemetry ingestion pipelines "
                "and developer dashboards. You will pair daily with senior engineers and ship production code."
            ),
            "• Build and test REST endpoints in Python\n• Write clean SQL queries and unit tests\n• Participate in weekly architecture reviews",
            "open",
            "2027-02-28",
            now,
        ),
        (
            company_ids[0],
            hr_novatech,
            "Backend Systems Engineer",
            "Cloud Observability",
            "Full-time",
            "Remote",
            "Remote (Global)",
            95000,
            135000,
            "USD",
            "Mid-Senior",
            json.dumps(["Python", "Distributed Systems", "Docker", "SQL", "AWS"]),
            (
                "Design high-throughput distributed logging and alerting services handling 2M+ events/minute. "
                "Direct interview loop with the hiring engineering manager and verified HR team."
            ),
            "• Architect fault-tolerant backend microservices\n• Optimize database indexing and query latency\n• Mentor junior engineers and interns",
            "open",
            "2027-03-15",
            now,
        ),
        (
            company_ids[1],
            hr_greengrid,
            "Junior Full-Stack Developer (CleanTech)",
            "Grid Intelligence",
            "Full-time",
            "Hybrid",
            "Austin, TX",
            80000,
            105000,
            "USD",
            "Entry Level",
            json.dumps(["JavaScript", "Python", "Data Visualization", "SQL"]),
            (
                "Build operator-facing web applications that visualize solar and battery microgrid health in real time. "
                "Ideal for recent graduates or early-career developers passionate about climate tech."
            ),
            "• Develop responsive web dashboards\n• Integrate live telemetry WebSocket/REST APIs\n• Collaborate with hardware and energy analysts",
            "open",
            "2027-03-01",
            now,
        ),
        (
            company_ids[1],
            hr_greengrid,
            "Energy Data Science Intern",
            "Forecasting & ML",
            "Internship",
            "Onsite",
            "Austin, TX",
            32000,
            42000,
            "USD",
            "Student / Intern",
            json.dumps(["Python", "NumPy", "SciPy", "Time Series"]),
            (
                "Work alongside applied ML researchers to forecast regional renewable load curves and reduce grid curtailment."
            ),
            "• Clean and validate weather & smart-meter datasets\n• Benchmark forecasting models\n• Present findings to engineering leadership",
            "open",
            "2027-02-15",
            now,
        ),
        (
            company_ids[2],
            hr_finpulse,
            "Product Security & Fraud Analyst",
            "Trust & Risk",
            "Full-time",
            "Hybrid",
            "London, UK",
            90000,
            120000,
            "USD",
            "Mid Level",
            json.dumps(["Python", "SQL", "Security", "API Design"]),
            (
                "Protect global B2B payment flows by building anomaly detection rules and reviewing API authentication architecture."
            ),
            "• Audit payment API endpoints for abuse patterns\n• Automate risk scoring pipelines\n• Partner with verified compliance teams",
            "open",
            "2027-03-20",
            now,
        ),
    ]

    job_ids: list[int] = []
    for j in jobs:
        cur = conn.execute(
            """
            INSERT INTO jobs (
                company_id, posted_by_user_id, title, department, job_type, work_mode,
                location, salary_min, salary_max, currency, experience_level, skills,
                description, responsibilities, status, deadline, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            j,
        )
        job_ids.append(int(cur.lastrowid))

    # Seed one application for Aarav so the tracker is immediately illustrative
    conn.execute(
        """
        INSERT INTO applications (job_id, applicant_id, cover_note, status, hr_note, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_ids[0],
            student_id,
            "I built a distributed log collector in Python for my capstone project and would love to contribute to NovaTech's Platform team.",
            "Shortlisted",
            "Strong Python fundamentals — scheduling technical screen.",
            now,
            now,
        ),
    )

    # Seed community posts
    posts = [
        (
            hr_novatech,
            (
                "We just opened our Summer 2027 Software Engineering Internships at NovaTech Systems! "
                "Every listing on VeriHire is posted directly from our verified @novatech.io HR Office ID "
                "so students never have to worry about ghost jobs or unverified third-party recruiters."
            ),
            "Hiring Announcement",
            now,
        ),
        (
            hr_greengrid,
            (
                "Tip for students & early-career engineers applying to CleanTech roles: share a short note "
                "explaining one real problem you debugged end-to-end. Clear thinking stands out far more than buzzwords."
            ),
            "Recruiter Advice",
            now,
        ),
        (
            student_id,
            (
                "Excited to share that I completed my SQL & Python backend API project this week! "
                "Looking for verified 2027 SWE internships where I can learn production systems."
            ),
            "Student Milestone",
            now,
        ),
        (
            general_id,
            (
                "Switched to VeriHire because every company profile shows its legal registration ID, official domain, "
                "and verified HR contact. Makes job searching much more transparent."
            ),
            "Career Update",
            now,
        ),
    ]
    post_ids: list[int] = []
    for p in posts:
        cur = conn.execute(
            "INSERT INTO posts (author_id, content, tag, created_at) VALUES (?, ?, ?, ?)",
            p,
        )
        post_ids.append(int(cur.lastrowid))

    conn.execute(
        "INSERT INTO post_likes (post_id, user_id, created_at) VALUES (?, ?, ?)",
        (post_ids[0], student_id, now),
    )
    conn.execute(
        "INSERT INTO post_likes (post_id, user_id, created_at) VALUES (?, ?, ?)",
        (post_ids[0], general_id, now),
    )
    conn.execute(
        "INSERT INTO post_comments (post_id, author_id, content, created_at) VALUES (?, ?, ?, ?)",
        (post_ids[0], student_id, "Applied! Love that the company registration and office ID are verified upfront.", now),
    )

    conn.commit()
