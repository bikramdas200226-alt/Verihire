"use strict";

/* ---- Safe DOM Builder & Utilities ---- */
function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, val] of Object.entries(attrs || {})) {
    if (val === null || val === undefined || val === false) continue;
    if (key === "class") {
      node.className = val;
    } else if (key === "style" && typeof val === "object") {
      Object.assign(node.style, val);
    } else if (key.startsWith("on") && typeof val === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), val);
    } else if (key === "value" && ("value" in node)) {
      node.value = val;
    } else if (key === "checked" && ("checked" in node)) {
      node.checked = Boolean(val);
    } else {
      node.setAttribute(key, val === true ? "" : String(val));
    }
  }
  const list = Array.isArray(children) ? children : [children];
  for (const child of list) {
    if (child === null || child === undefined || child === false) continue;
    if (typeof child === "string" || typeof child === "number") {
      node.appendChild(document.createTextNode(String(child)));
    } else {
      node.appendChild(child);
    }
  }
  return node;
}

function initials(name) {
  const parts = String(name || "VH").trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function formatSalary(job) {
  const min = Number(job.salary_min || 0);
  const max = Number(job.salary_max || 0);
  const cur = job.currency || "USD";
  if (!min && !max) return "Competitive";
  const fmt = (n) => `${cur} ${n.toLocaleString()}`;
  if (min && max) return `${fmt(min)} - ${fmt(max)} / yr`;
  return fmt(min || max);
}

function isMobileViewport() {
  return window.innerWidth <= 768 || document.body.classList.contains("mobile-preview");
}

function showToast(message, type = "info") {
  const root = document.getElementById("toast-root");
  const item = el("div", { class: `toast toast-${type}` }, message);
  root.appendChild(item);
  setTimeout(() => {
    item.remove();
  }, 3600);
}

async function apiFetch(url, options = {}) {
  const init = {
    method: options.method || "GET",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    credentials: "same-origin",
  };
  if (options.body !== undefined) {
    init.body = JSON.stringify(options.body);
  }
  const resp = await fetch(url, init);
  let data = {};
  try {
    data = await resp.json();
  } catch {
    data = {};
  }
  if (!resp.ok) {
    throw new Error(data.error || `Request failed (${resp.status})`);
  }
  return data;
}

/* ---- Application State ---- */
const state = {
  user: null,
  view: "feed",
  searchQuery: "",
  jobs: [],
  selectedJobId: null,
  jobFilters: {
    job_type: "All",
    work_mode: "All",
    savedOnly: false,
  },
  companies: [],
  posts: [],
  applications: [],
  savedJobs: [],
  workspaceTab: "applications", // student: applications | saved; hr: jobs | post | company
  hrJobs: [],
  selectedHrJobId: null,
  hrApplicants: [],
  pendingDevOtp: null,
  mobilePreview: false,
};

/* ---- Modal Management ---- */
function openModal(contentNode, large = false) {
  const root = document.getElementById("modal-root");
  root.innerHTML = "";
  const card = el("div", { class: `modal-card ${large ? "modal-lg" : ""}` }, contentNode);
  card.addEventListener("click", (e) => e.stopPropagation());
  root.appendChild(card);
  root.classList.remove("hidden");
  root.onclick = closeModal;
}

function closeModal() {
  const root = document.getElementById("modal-root");
  root.classList.add("hidden");
  root.innerHTML = "";
}

/* ---- Auth Modal (Student/General vs HR Verified Office ID) ---- */
function openAuthModal(initialPortal = "candidate", initialMode = "login") {
  let portal = initialPortal; // 'candidate' | 'hr'
  let mode = initialMode; // 'login' | 'register'
  let candidateRole = "student"; // 'student' | 'general'
  let errorText = "";

  const container = el("div", { class: "stack" });

  function renderModal() {
    container.innerHTML = "";

    const header = el("div", { class: "row-between" }, [
      el("div", {}, [
        el("h2", { style: { margin: "0", fontSize: "1.2rem" } },
          portal === "hr" ? "HR Verified Office ID Portal" : "Student & General Job Seeker Portal"),
        el("div", { class: "muted small" },
          portal === "hr"
            ? "Requires official corporate email, verified Office ID, and genuine company registration."
            : "Sign in or register as a Student or General Professional."),
      ]),
      el("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: closeModal }, "Close"),
    ]);

    const portalTabs = el("div", { class: "segmented" }, [
      el("button", {
        type: "button",
        class: `seg-btn ${portal === "candidate" ? "active" : ""}`,
        onclick: () => { portal = "candidate"; errorText = ""; renderModal(); },
      }, "Student / General"),
      el("button", {
        type: "button",
        class: `seg-btn ${portal === "hr" ? "active" : ""}`,
        onclick: () => { portal = "hr"; errorText = ""; renderModal(); },
      }, "HR Verified Office ID"),
    ]);

    const modeTabs = el("div", { class: "sub-tabs" }, [
      el("button", {
        type: "button",
        class: `sub-tab ${mode === "login" ? "active" : ""}`,
        onclick: () => { mode = "login"; errorText = ""; renderModal(); },
      }, "Sign In"),
      el("button", {
        type: "button",
        class: `sub-tab ${mode === "register" ? "active" : ""}`,
        onclick: () => { mode = "register"; errorText = ""; renderModal(); },
      }, portal === "hr" ? "Register Verified HR & Company" : "Create Account"),
    ]);

    container.append(header, portalTabs, modeTabs);
    if (errorText) {
      container.appendChild(el("div", { class: "alert alert-error", id: "auth-error-box" }, errorText));
    }

    if (mode === "login") {
      container.appendChild(buildLoginForm());
    } else if (portal === "candidate") {
      container.appendChild(buildCandidateRegisterForm());
    } else {
      container.appendChild(buildHrRegisterForm());
    }
  }

  function buildLoginForm() {
    const emailInput = el("input", {
      type: "email",
      required: true,
      id: "login-email",
      placeholder: portal === "hr" ? "you@companydomain.com" : "you@university.edu or personal email",
    });
    const officeIdInput = el("input", {
      type: "text",
      required: portal === "hr",
      id: "login-office-id",
      placeholder: "e.g., NT-HR-1042",
    });
    const passwordInput = el("input", {
      type: "password",
      required: true,
      id: "login-password",
      placeholder: "Enter password",
    });

    const form = el("form", {
      class: "form-grid",
      onsubmit: async (e) => {
        e.preventDefault();
        errorText = "";
        try {
          const payload = {
            login_type: portal,
            email: emailInput.value.trim(),
            password: passwordInput.value,
          };
          if (portal === "hr") {
            payload.office_id = officeIdInput.value.trim();
          }
          const res = await apiFetch("/api/auth/login", { method: "POST", body: payload });
          state.user = res.user;
          state.pendingDevOtp = res.dev_verification_code || null;
          closeModal();
          showToast(`Welcome back, ${res.user.full_name}!`, "success");
          await refreshAllData();
          if (res.verification_required) {
            openOfficeVerificationModal();
          }
        } catch (err) {
          errorText = err.message;
          renderModal();
        }
      },
    });

    form.appendChild(el("div", { class: "field" }, [
      el("label", { for: "login-email" }, portal === "hr" ? "Official Corporate Email" : "Email Address"),
      emailInput,
    ]));

    if (portal === "hr") {
      form.appendChild(el("div", { class: "field" }, [
        el("label", { for: "login-office-id" }, "Verified Office / Employee ID"),
        officeIdInput,
        el("span", { class: "field-hint" }, "Personal emails (gmail.com, yahoo.com, etc.) are blocked for HR login."),
      ]));
    }

    form.appendChild(el("div", { class: "field" }, [
      el("label", { for: "login-password" }, "Password"),
      passwordInput,
    ]));

    form.appendChild(el("button", { type: "submit", class: "btn btn-primary btn-block" },
      portal === "hr" ? "Sign In with Verified Office ID" : "Sign In"));

    // Quick Demo Credentials Box
    const demoBox = el("div", { class: "alert alert-info stack", style: { gap: "8px", marginTop: "6px" } }, [
      el("strong", { class: "small" }, "Quick Demo Accounts (Password: Demo@1234)"),
      el("div", { class: "row wrap" },
        portal === "hr"
          ? [
              el("button", {
                type: "button",
                class: "btn btn-ghost btn-sm",
                onclick: () => {
                  emailInput.value = "priya.sharma@novatech.io";
                  officeIdInput.value = "NT-HR-1042";
                  passwordInput.value = "Demo@1234";
                },
              }, "Fill NovaTech HR (NT-HR-1042)"),
              el("button", {
                type: "button",
                class: "btn btn-ghost btn-sm",
                onclick: () => {
                  emailInput.value = "marcus.chen@greengrid.org";
                  officeIdInput.value = "GG-HR-2088";
                  passwordInput.value = "Demo@1234";
                },
              }, "Fill GreenGrid HR (GG-HR-2088)"),
            ]
          : [
              el("button", {
                type: "button",
                class: "btn btn-ghost btn-sm",
                onclick: () => {
                  emailInput.value = "aarav.student@university.edu";
                  passwordInput.value = "Demo@1234";
                },
              }, "Fill Student Demo (Aarav)"),
              el("button", {
                type: "button",
                class: "btn btn-ghost btn-sm",
                onclick: () => {
                  emailInput.value = "maya.lin@personalmail.org";
                  passwordInput.value = "Demo@1234";
                },
              }, "Fill General Pro Demo (Maya)"),
            ]
      ),
    ]);
    form.appendChild(demoBox);
    return form;
  }

  function buildCandidateRegisterForm() {
    const roleSelect = el("select", {
      id: "reg-cand-role",
      value: candidateRole,
      onchange: (e) => { candidateRole = e.target.value; renderModal(); },
    }, [
      el("option", { value: "student", selected: candidateRole === "student" }, "Student (University / College)"),
      el("option", { value: "general", selected: candidateRole === "general" }, "General Professional / Job Seeker"),
    ]);

    const nameInput = el("input", { type: "text", required: true, placeholder: "Full Name" });
    const emailInput = el("input", { type: "email", required: true, placeholder: "you@university.edu or email" });
    const passwordInput = el("input", { type: "password", required: true, minlength: 6, placeholder: "Min 6 characters" });
    const instInput = el("input", {
      type: "text",
      required: true,
      placeholder: candidateRole === "student" ? "e.g., MIT / IIT Delhi" : "e.g., Software Developer",
    });
    const extraNumInput = el("input", {
      type: "number",
      placeholder: candidateRole === "student" ? "2027" : "3",
      min: candidateRole === "student" ? 1990 : 0,
      max: candidateRole === "student" ? 2035 : 60,
    });
    const locationInput = el("input", { type: "text", placeholder: "City, Country" });
    const skillsInput = el("input", { type: "text", placeholder: "Python, SQL, React, Communication" });

    const form = el("form", {
      class: "form-grid",
      onsubmit: async (e) => {
        e.preventDefault();
        errorText = "";
        try {
          const body = {
            role: candidateRole,
            full_name: nameInput.value.trim(),
            email: emailInput.value.trim(),
            password: passwordInput.value,
            institution_or_title: instInput.value.trim(),
            location: locationInput.value.trim(),
            skills: skillsInput.value,
          };
          if (candidateRole === "student" && extraNumInput.value) {
            body.graduation_year = Number(extraNumInput.value);
          } else if (candidateRole === "general" && extraNumInput.value) {
            body.experience_years = Number(extraNumInput.value);
          }
          const res = await apiFetch("/api/auth/register", { method: "POST", body });
          state.user = res.user;
          closeModal();
          showToast("Account created! Welcome to VeriHire.", "success");
          await refreshAllData();
        } catch (err) {
          errorText = err.message;
          renderModal();
        }
      },
    }, [
      el("div", { class: "field" }, [el("label", {}, "Account Type"), roleSelect]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Full Name *"), nameInput]),
        el("div", { class: "field" }, [el("label", {}, "Email Address *"), emailInput]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Password *"), passwordInput]),
        el("div", { class: "field" }, [el("label", {}, "Location"), locationInput]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [
          el("label", {}, candidateRole === "student" ? "University / College *" : "Current Title *"),
          instInput,
        ]),
        el("div", { class: "field" }, [
          el("label", {}, candidateRole === "student" ? "Graduation Year" : "Years of Experience"),
          extraNumInput,
        ]),
      ]),
      el("div", { class: "field" }, [el("label", {}, "Skills (comma separated)"), skillsInput]),
      el("button", { type: "submit", class: "btn btn-primary btn-block" }, "Create Account"),
    ]);

    return form;
  }

  function buildHrRegisterForm() {
    const fullName = el("input", { type: "text", required: true, placeholder: "e.g., Jordan Taylor" });
    const email = el("input", { type: "email", required: true, placeholder: "jordan@yourcompany.com" });
    const officeId = el("input", { type: "text", required: true, placeholder: "e.g., AC-HR-4021" });
    const designation = el("input", { type: "text", required: true, placeholder: "e.g., Talent Acquisition Lead" });
    const password = el("input", { type: "password", required: true, minlength: 8, placeholder: "Min 8 characters" });
    const companyName = el("input", { type: "text", required: true, placeholder: "Legal Company Name" });
    const companyWebsite = el("input", { type: "text", required: true, placeholder: "https://yourcompany.com" });
    const regId = el("input", { type: "text", required: true, placeholder: "CIN / EIN / Tax Registration ID" });
    const industry = el("input", { type: "text", required: true, placeholder: "e.g., Software & AI" });
    const companySize = el("select", {}, [
      el("option", { value: "1-50 employees" }, "1-50 employees"),
      el("option", { value: "51-200 employees" }, "51-200 employees"),
      el("option", { value: "201-500 employees" }, "201-500 employees"),
      el("option", { value: "500-1,000 employees" }, "500-1,000 employees"),
      el("option", { value: "1,000+ employees" }, "1,000+ employees"),
    ]);
    const foundedYear = el("input", { type: "number", required: true, min: 1800, max: 2026, value: 2020 });
    const headquarters = el("input", { type: "text", required: true, placeholder: "City, Country" });
    const about = el("textarea", {
      rows: 3,
      required: true,
      placeholder: "Genuine company description, products, and hiring standards...",
    });

    return el("form", {
      class: "form-grid",
      onsubmit: async (e) => {
        e.preventDefault();
        errorText = "";
        try {
          const body = {
            role: "hr",
            full_name: fullName.value.trim(),
            email: email.value.trim(),
            office_id: officeId.value.trim(),
            institution_or_title: designation.value.trim(),
            password: password.value,
            company_name: companyName.value.trim(),
            company_website: companyWebsite.value.trim(),
            registration_id: regId.value.trim(),
            industry: industry.value.trim(),
            company_size: companySize.value,
            founded_year: Number(foundedYear.value),
            headquarters: headquarters.value.trim(),
            about: about.value.trim(),
          };
          const res = await apiFetch("/api/auth/register", { method: "POST", body });
          state.user = res.user;
          state.pendingDevOtp = res.dev_verification_code || null;
          closeModal();
          showToast("HR account created! Please verify your 6-digit Office Email code.", "info");
          await refreshAllData();
          openOfficeVerificationModal();
        } catch (err) {
          errorText = err.message;
          renderModal();
        }
      },
    }, [
      el("div", { class: "alert alert-info small" },
        "Verification Rule: Official email domain must match your company website domain, and personal email providers are blocked."),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "HR Full Name *"), fullName]),
        el("div", { class: "field" }, [el("label", {}, "Official Work Email *"), email]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Office / Employee ID *"), officeId]),
        el("div", { class: "field" }, [el("label", {}, "HR Designation *"), designation]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Password (8+ chars) *"), password]),
        el("div", { class: "field" }, [el("label", {}, "Legal Company Name *"), companyName]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Official Website *"), companyWebsite]),
        el("div", { class: "field" }, [el("label", {}, "Company Registration / CIN / EIN *"), regId]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Industry *"), industry]),
        el("div", { class: "field" }, [el("label", {}, "Company Size *"), companySize]),
      ]),
      el("div", { class: "form-row-2" }, [
        el("div", { class: "field" }, [el("label", {}, "Founded Year *"), foundedYear]),
        el("div", { class: "field" }, [el("label", {}, "Headquarters *"), headquarters]),
      ]),
      el("div", { class: "field" }, [el("label", {}, "Genuine Company Overview *"), about]),
      el("button", { type: "submit", class: "btn btn-verified btn-block" }, "Register & Send Office Verification Code"),
    ]);
  }

  renderModal();
  openModal(container, portal === "hr" && mode === "register");
}

/* ---- HR Office Email OTP Verification Modal ---- */
function openOfficeVerificationModal() {
  if (!state.user || state.user.role !== "hr" || state.user.office_verified) return;
  let errorText = "";
  const container = el("div", { class: "stack" });

  function render() {
    container.innerHTML = "";
    const codeInput = el("input", {
      type: "text",
      maxlength: 6,
      required: true,
      placeholder: "Enter 6-digit code",
      style: { letterSpacing: "0.25em", fontWeight: "700", fontSize: "1.1rem", textAlign: "center" },
    });

    container.append(
      el("div", { class: "row-between" }, [
        el("h2", { style: { margin: "0", fontSize: "1.15rem" } }, "Verify Official HR Office ID"),
        el("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: closeModal }, "Later"),
      ]),
      el("p", { class: "small muted", style: { margin: "0" } },
        `Enter the 6-digit verification code sent to ${state.user.email} for Office ID ${state.user.office_id}.`),
    );

    if (state.pendingDevOtp) {
      container.appendChild(
        el("div", { class: "alert alert-info small" }, [
          el("strong", {}, "Simulated Corporate Inbox: "),
          `Your 6-digit verification code is `,
          el("strong", {}, state.pendingDevOtp),
        ])
      );
    }
    if (errorText) {
      container.appendChild(el("div", { class: "alert alert-error" }, errorText));
    }

    const form = el("form", {
      class: "form-grid",
      onsubmit: async (e) => {
        e.preventDefault();
        errorText = "";
        try {
          const res = await apiFetch("/api/auth/verify-office", {
            method: "POST",
            body: { code: codeInput.value.trim() },
          });
          state.user = res.user;
          state.pendingDevOtp = null;
          closeModal();
          showToast(res.message || "Office ID verified!", "success");
          await refreshAllData();
        } catch (err) {
          errorText = err.message;
          render();
        }
      },
    }, [
      el("div", { class: "field" }, [el("label", {}, "6-Digit Corporate Verification Code"), codeInput]),
      el("div", { class: "row" }, [
        el("button", { type: "submit", class: "btn btn-verified", style: { flex: 1 } }, "Verify Office ID"),
        el("button", {
          type: "button",
          class: "btn btn-ghost",
          onclick: async () => {
            try {
              const r = await apiFetch("/api/auth/resend-office-code", { method: "POST", body: {} });
              state.pendingDevOtp = r.dev_verification_code || null;
              showToast("Fresh code generated!", "info");
              render();
            } catch (err) {
              errorText = err.message;
              render();
            }
          },
        }, "Resend Code"),
      ]),
    ]);

    container.appendChild(form);
  }

  render();
  openModal(container);
}

/* ---- Topbar Auth Area & Nav State ---- */
function renderTopbarAuth() {
  const area = document.getElementById("topbar-auth-area");
  area.innerHTML = "";

  const wsLabel = document.getElementById("nav-workspace-label");
  const mWsLabel = document.getElementById("mobile-workspace-label");
  if (state.user && state.user.role === "hr") {
    wsLabel.textContent = "HR Studio";
    mWsLabel.textContent = "HR Studio";
  } else {
    wsLabel.textContent = "Applications";
    mWsLabel.textContent = "Applied";
  }

  if (!state.user) {
    area.append(
      el("button", {
        type: "button",
        class: "btn btn-outline btn-sm",
        onclick: () => openAuthModal("candidate", "login"),
      }, "Student / General"),
      el("button", {
        type: "button",
        class: "btn btn-primary btn-sm",
        onclick: () => openAuthModal("hr", "login"),
      }, "HR Office Login")
    );
    return;
  }

  const badge = state.user.role === "hr"
    ? el("span", {
        class: `badge ${state.user.office_verified ? "badge-verified" : "badge-warning"} desktop-only`,
      }, state.user.office_verified ? `✓ ${state.user.office_id}` : "Unverified HR")
    : el("span", { class: "badge badge-primary desktop-only" },
        state.user.role === "student" ? "Student" : "Professional");

  area.append(
    badge,
    el("button", {
      type: "button",
      class: "btn btn-ghost btn-sm",
      onclick: async () => {
        await apiFetch("/api/auth/logout", { method: "POST", body: {} });
        state.user = null;
        state.pendingDevOtp = null;
        state.applications = [];
        state.savedJobs = [];
        state.hrJobs = [];
        showToast("Signed out safely.", "info");
        await refreshAllData();
      },
    }, "Sign Out")
  );
}

function updateActiveNavTabs() {
  document.querySelectorAll(".nav-tab, .mobile-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === state.view);
  });
}

/* ---- Company Detail Modal (Genuine Company Information) ---- */
async function openCompanyDetailModal(companyId) {
  try {
    const res = await apiFetch(`/api/companies/${companyId}`);
    const comp = res.company;

    const checksNode = el("div", { class: "trust-box" }, [
      el("div", { class: "row-between" }, [
        el("strong", { class: "small" }, "Genuine Company Verification Audit"),
        el("span", { class: `badge ${comp.is_verified ? "badge-verified" : "badge-warning"}` },
          comp.is_verified ? "✓ Verified Genuine Company" : "Pending Verification"),
      ]),
      ...comp.verification_checks.map((chk) =>
        el("div", { class: "trust-row" }, [
          el("span", {}, `${chk.passed ? "✓" : "○"} ${chk.label}`),
          el("span", { class: "muted" }, chk.detail),
        ])
      ),
    ]);

    const metaGrid = el("div", { class: "two-col-grid small" }, [
      el("div", {}, [el("strong", {}, "Registration / CIN / EIN: "), comp.registration_id]),
      el("div", {}, [el("strong", {}, "Official Domain: "), `@${comp.domain}`]),
      el("div", {}, [el("strong", {}, "Industry: "), comp.industry]),
      el("div", {}, [el("strong", {}, "Company Size: "), comp.company_size]),
      el("div", {}, [el("strong", {}, "Headquarters: "), comp.headquarters]),
      el("div", {}, [el("strong", {}, "Founded: "), String(comp.founded_year)]),
    ]);

    const hrList = el("div", { class: "stack", style: { gap: "8px" } }, [
      el("strong", { class: "small" }, "Verified HR Representatives"),
      ...comp.verified_hr_contacts.map((hr) =>
        el("div", { class: "card card-tight row-between wrap" }, [
          el("div", {}, [
            el("div", { style: { fontWeight: "700" } }, hr.full_name),
            el("div", { class: "muted xs" }, `${hr.designation} • ${hr.email}`),
          ]),
          el("span", { class: `badge ${hr.office_verified ? "badge-verified" : "badge-warning"}` },
            hr.office_verified ? `✓ Office ID: ${hr.office_id}` : `Pending (${hr.office_id})`),
        ])
      ),
    ]);

    const jobsSection = el("div", { class: "stack", style: { gap: "8px" } }, [
      el("strong", { class: "small" }, `Open Verified Positions (${comp.open_jobs.length})`),
      ...(comp.open_jobs.length === 0
        ? [el("div", { class: "muted small" }, "No open positions right now.")]
        : comp.open_jobs.map((job) =>
            el("div", { class: "card card-tight row-between wrap" }, [
              el("div", {}, [
                el("div", { style: { fontWeight: "700" } }, job.title),
                el("div", { class: "muted xs" }, `${job.job_type} • ${job.work_mode} • ${job.location}`),
              ]),
              el("button", {
                type: "button",
                class: "btn btn-outline btn-sm",
                onclick: () => {
                  closeModal();
                  state.selectedJobId = job.id;
                  setView("jobs");
                },
              }, "View Job"),
            ])
          )),
    ]);

    const body = el("div", { class: "stack" }, [
      el("div", { class: "row-between" }, [
        el("div", { class: "row" }, [
          el("div", { class: "company-logo", style: { background: comp.logo_color } }, initials(comp.name)),
          el("div", {}, [
            el("h2", { style: { margin: "0", fontSize: "1.2rem" } }, comp.name),
            el("a", { href: comp.website, target: "_blank", rel: "noopener noreferrer", class: "small" }, comp.website),
          ]),
        ]),
        el("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: closeModal }, "Close"),
      ]),
      checksNode,
      el("p", { class: "small", style: { margin: "0" } }, comp.about),
      metaGrid,
      hrList,
      jobsSection,
    ]);

    openModal(body, true);
  } catch (err) {
    showToast(err.message, "error");
  }
}

/* ---- Apply Job Modal ---- */
function openApplyModal(job) {
  if (!state.user) {
    openAuthModal("candidate", "login");
    return;
  }
  if (state.user.role === "hr") {
    showToast("HR accounts cannot apply to jobs. Sign in as a Student or General user.", "error");
    return;
  }

  let errorText = "";
  const container = el("div", { class: "stack" });
  const coverNote = el("textarea", {
    rows: 4,
    placeholder: "Briefly highlight why you fit this role, relevant projects, or availability...",
  });

  function render() {
    container.innerHTML = "";
    container.append(
      el("div", { class: "row-between" }, [
        el("div", {}, [
          el("h2", { style: { margin: "0", fontSize: "1.15rem" } }, `Apply to ${job.title}`),
          el("div", { class: "muted small" }, `${job.company.name} • Direct to Verified HR (${job.posted_by.office_id})`),
        ]),
        el("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: closeModal }, "Close"),
      ]),
      errorText ? el("div", { class: "alert alert-error" }, errorText) : null,
      el("div", { class: "card card-tight", style: { background: "var(--surface-alt)" } }, [
        el("div", { class: "small" }, [el("strong", {}, "Applicant: "), `${state.user.full_name} (${state.user.email})`]),
        el("div", { class: "xs muted" }, `${state.user.institution_or_title} • Skills: ${(state.user.skills || []).join(", ") || "Not listed"}`),
      ]),
      el("form", {
        class: "form-grid",
        onsubmit: async (e) => {
          e.preventDefault();
          try {
            const res = await apiFetch(`/api/jobs/${job.id}/apply`, {
              method: "POST",
              body: { cover_note: coverNote.value.trim() },
            });
            closeModal();
            showToast(res.message || "Application submitted!", "success");
            await refreshAllData();
          } catch (err) {
            errorText = err.message;
            render();
          }
        },
      }, [
        el("div", { class: "field" }, [el("label", {}, "Cover Note (Optional)"), coverNote]),
        el("button", { type: "submit", class: "btn btn-primary btn-block" }, "Submit Verified Application"),
      ])
    );
  }

  render();
  openModal(container);
}

/* ---- View: Feed ---- */
function renderFeedView(main) {
  const showBanner = !state.user;
  if (showBanner) {
    main.appendChild(
      el("section", { class: "hero-banner" }, [
        el("h1", {}, "Verified Careers. Genuine Companies. Zero Ghost Jobs."),
        el("p", {},
          "A LinkedIn-style mobile app & web network with dedicated Student / General Job Seeker accounts and Verified HR Office IDs backed by real company registration."),
        el("div", { class: "row wrap" }, [
          el("button", {
            type: "button",
            class: "btn",
            style: { background: "#fff", color: "#0a66c2" },
            onclick: () => openAuthModal("candidate", "login"),
          }, "Student / General Login"),
          el("button", {
            type: "button",
            class: "btn",
            style: { background: "#057642", color: "#fff" },
            onclick: () => openAuthModal("hr", "login"),
          }, "HR Verified Office ID Login"),
          el("button", {
            type: "button",
            class: "btn",
            style: { background: "rgba(255,255,255,0.16)", color: "#fff", borderColor: "rgba(255,255,255,0.4)" },
            onclick: () => setView("jobs"),
          }, "Browse Open Jobs"),
        ]),
      ])
    );
  }

  if (state.user && state.user.role === "hr" && !state.user.office_verified) {
    main.appendChild(
      el("div", { class: "alert alert-warning row-between wrap", style: { marginBottom: "14px" } }, [
        el("span", {}, `Your HR account (${state.user.office_id}) needs 6-digit corporate email verification before posting jobs.`),
        el("button", { type: "button", class: "btn btn-verified btn-sm", onclick: openOfficeVerificationModal }, "Verify Office ID Now"),
      ])
    );
  }

  const grid = el("div", { class: "feed-grid" });

  // Left Sidebar
  const leftCol = el("aside", { class: "feed-left stack" });
  if (state.user) {
    leftCol.appendChild(
      el("div", { class: "card stack", style: { gap: "10px", textAlign: "center" } }, [
        el("div", { class: "avatar avatar-lg", style: { margin: "0 auto" } }, initials(state.user.full_name)),
        el("div", {}, [
          el("div", { style: { fontWeight: "700" } }, state.user.full_name),
          el("div", { class: "xs muted" }, state.user.headline || state.user.institution_or_title),
        ]),
        state.user.role === "hr"
          ? el("span", { class: `badge ${state.user.office_verified ? "badge-verified" : "badge-warning"}` },
              state.user.office_verified ? `✓ Verified Office ID: ${state.user.office_id}` : "Verification Pending")
          : el("span", { class: "badge badge-primary" },
              state.user.role === "student" ? "Student Account" : "General Account"),
        el("button", {
          type: "button",
          class: "btn btn-ghost btn-sm btn-block",
          onclick: () => setView("profile"),
        }, "View & Edit Profile"),
      ])
    );
  } else {
    leftCol.appendChild(
      el("div", { class: "card stack", style: { gap: "10px" } }, [
        el("strong", {}, "Dual Verified Access"),
        el("p", { class: "xs muted", style: { margin: "0" } },
          "Students & job seekers apply with one click. HR teams sign in with verified corporate domains and Office IDs."),
        el("button", {
          type: "button",
          class: "btn btn-primary btn-sm btn-block",
          onclick: () => openAuthModal("candidate", "register"),
        }, "Join as Student / General"),
        el("button", {
          type: "button",
          class: "btn btn-outline btn-sm btn-block",
          onclick: () => openAuthModal("hr", "register"),
        }, "Register HR Office ID"),
      ])
    );
  }

  // Center Feed
  const centerCol = el("section", { class: "stack" });
  if (state.user) {
    const postInput = el("textarea", {
      rows: 2,
      placeholder: state.user.role === "hr"
        ? "Share a verified hiring announcement or recruiter tip..."
        : "Share a project milestone, internship goal, or career update...",
    });
    const tagSelect = el("select", {}, [
      el("option", { value: "Career Update" }, "Career Update"),
      el("option", { value: "Hiring Announcement" }, "Hiring Announcement"),
      el("option", { value: "Student Milestone" }, "Student Milestone"),
      el("option", { value: "Recruiter Advice" }, "Recruiter Advice"),
      el("option", { value: "Tech Insight" }, "Tech Insight"),
    ]);
    centerCol.appendChild(
      el("form", {
        class: "card form-grid",
        onsubmit: async (e) => {
          e.preventDefault();
          if (!postInput.value.trim()) return;
          try {
            await apiFetch("/api/posts", {
              method: "POST",
              body: { content: postInput.value.trim(), tag: tagSelect.value },
            });
            postInput.value = "";
            showToast("Post published!", "success");
            await loadPosts();
            renderCurrentView();
          } catch (err) {
            showToast(err.message, "error");
          }
        },
      }, [
        postInput,
        el("div", { class: "row-between wrap" }, [
          tagSelect,
          el("button", { type: "submit", class: "btn btn-primary btn-sm" }, "Post Update"),
        ]),
      ])
    );
  }

  if (state.posts.length === 0) {
    centerCol.appendChild(el("div", { class: "card muted" }, "No community updates yet."));
  } else {
    for (const post of state.posts) {
      centerCol.appendChild(buildPostCard(post));
    }
  }

  // Right Sidebar
  const rightCol = el("aside", { class: "feed-right stack" });
  rightCol.appendChild(
    el("div", { class: "card stack", style: { gap: "10px" } }, [
      el("div", { class: "row-between" }, [
        el("strong", { class: "small" }, "Verified Companies"),
        el("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: () => setView("companies") }, "All"),
      ]),
      ...state.companies.slice(0, 4).map((c) =>
        el("div", {
          class: "row",
          style: { cursor: "pointer" },
          onclick: () => openCompanyDetailModal(c.id),
        }, [
          el("div", { class: "company-logo", style: { width: "36px", height: "36px", background: c.logo_color, fontSize: "0.8rem" } },
            initials(c.name)),
          el("div", { style: { minWidth: 0 } }, [
            el("div", { class: "small", style: { fontWeight: "700" } }, c.name),
            el("div", { class: "xs muted" }, `${c.is_verified ? "✓ Verified" : "Pending"} • ${c.open_jobs_count} jobs`),
          ]),
        ])
      ),
    ])
  );

  grid.append(leftCol, centerCol, rightCol);
  main.appendChild(grid);
}

function buildPostCard(post) {
  const author = post.author;
  const roleBadge = author.role === "hr"
    ? el("span", { class: `badge ${author.office_verified ? "badge-verified" : "badge-warning"}` },
        author.office_verified ? `✓ Verified HR (${author.office_id})` : "HR")
    : el("span", { class: "badge badge-neutral" }, author.role === "student" ? "Student" : "Professional");

  const commentInput = el("input", { type: "text", placeholder: "Add a constructive comment..." });
  const commentsContainer = el("div", { class: "comments-box" }, [
    ...post.comments.map((c) =>
      el("div", { class: "comment-item" }, [
        el("div", { class: "row", style: { gap: "6px" } }, [
          el("strong", { class: "xs" }, c.author_name),
          c.author_role === "hr" && c.author_office_verified
            ? el("span", { class: "badge badge-verified", style: { fontSize: "0.65rem" } }, "✓ HR")
            : null,
          el("span", { class: "xs muted" }, formatDate(c.created_at)),
        ]),
        el("div", { class: "small" }, c.content),
      ])
    ),
    state.user
      ? el("form", {
          class: "row",
          onsubmit: async (e) => {
            e.preventDefault();
            if (!commentInput.value.trim()) return;
            try {
              await apiFetch(`/api/posts/${post.id}/comments`, {
                method: "POST",
                body: { content: commentInput.value.trim() },
              });
              await loadPosts();
              renderCurrentView();
            } catch (err) {
              showToast(err.message, "error");
            }
          },
        }, [
          commentInput,
          el("button", { type: "submit", class: "btn btn-outline btn-sm" }, "Reply"),
        ])
      : null,
  ]);

  return el("article", { class: "card post-card" }, [
    el("div", { class: "row-between wrap" }, [
      el("div", { class: "row" }, [
        el("div", { class: "avatar" }, initials(author.full_name)),
        el("div", {}, [
          el("div", { class: "row wrap", style: { gap: "6px" } }, [
            el("strong", {}, author.full_name),
            roleBadge,
          ]),
          el("div", { class: "xs muted" }, `${author.headline || ""}${author.company_name ? ` • ${author.company_name}` : ""}`),
        ]),
      ]),
      el("span", { class: "badge badge-primary" }, post.tag),
    ]),
    el("p", { class: "post-content" }, post.content),
    el("div", { class: "post-actions" }, [
      el("button", {
        type: "button",
        class: `btn btn-sm ${post.liked_by_me ? "btn-primary" : "btn-ghost"}`,
        onclick: async () => {
          if (!state.user) {
            openAuthModal("candidate", "login");
            return;
          }
          try {
            await apiFetch(`/api/posts/${post.id}/like`, { method: "POST", body: {} });
            await loadPosts();
            renderCurrentView();
          } catch (err) {
            showToast(err.message, "error");
          }
        },
      }, `${post.liked_by_me ? "♥" : "♡"} Like (${post.likes_count})`),
      el("span", { class: "xs muted" }, `${post.comments.length} comment(s) • ${formatDate(post.created_at)}`),
    ]),
    post.comments.length > 0 || state.user ? commentsContainer : null,
  ]);
}

/* ---- View: Jobs ---- */
function buildJobDetailCard(job, inModal = false) {
  const company = job.company;
  return el("div", { class: "card stack" }, [
    el("div", { class: "row-between wrap" }, [
      el("div", { class: "row" }, [
        el("div", { class: "company-logo", style: { background: company.logo_color } }, initials(company.name)),
        el("div", {}, [
          el("h2", { style: { margin: "0", fontSize: "1.2rem" } }, job.title),
          el("div", { class: "small" }, [
            el("button", {
              type: "button",
              class: "btn-link",
              style: { background: "none", border: "none", padding: 0, color: "var(--primary)", fontWeight: 700, cursor: "pointer" },
              onclick: () => openCompanyDetailModal(company.id),
            }, company.name),
            ` • ${job.location} (${job.work_mode})`,
          ]),
        ]),
      ]),
      inModal
        ? el("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: closeModal }, "Close")
        : null,
    ]),
    el("div", { class: "row wrap", style: { gap: "6px" } }, [
      el("span", { class: `badge ${company.is_verified ? "badge-verified" : "badge-warning"}` },
        company.is_verified ? "✓ Verified Employer" : "Pending Verification"),
      el("span", { class: "badge badge-primary" }, job.job_type),
      el("span", { class: "badge badge-neutral" }, job.experience_level),
      el("span", { class: "badge badge-neutral" }, formatSalary(job)),
    ]),
    el("div", { class: "row wrap" }, [
      job.has_applied
        ? el("button", { type: "button", class: "btn btn-verified", disabled: true }, "✓ Applied")
        : el("button", {
            type: "button",
            class: "btn btn-primary",
            onclick: () => {
              if (inModal) closeModal();
              openApplyModal(job);
            },
          }, "Easy Apply"),
      el("button", {
        type: "button",
        class: "btn btn-outline",
        onclick: async () => {
          if (!state.user) {
            openAuthModal("candidate", "login");
            return;
          }
          try {
            const res = await apiFetch(`/api/jobs/${job.id}/save`, { method: "POST", body: {} });
            showToast(res.is_saved ? "Job saved!" : "Removed from saved jobs.", "info");
            await loadJobs();
            renderCurrentView();
          } catch (err) {
            showToast(err.message, "error");
          }
        },
      }, job.is_saved ? "Saved ✓" : "Save Job"),
      el("button", {
        type: "button",
        class: "btn btn-ghost btn-sm",
        onclick: () => openCompanyDetailModal(company.id),
      }, "View Genuine Company Info"),
    ]),
    el("div", { class: "trust-box" }, [
      el("strong", { class: "small" }, "Employer & HR Authenticity Check"),
      el("div", { class: "trust-row" }, [
        el("span", {}, "Company Registration"),
        el("strong", {}, company.registration_id),
      ]),
      el("div", { class: "trust-row" }, [
        el("span", {}, "Official Corporate Domain"),
        el("strong", {}, `@${company.domain}`),
      ]),
      el("div", { class: "trust-row" }, [
        el("span", {}, "Verified Hiring HR"),
        el("strong", {}, `${job.posted_by.full_name} (ID: ${job.posted_by.office_id})`),
      ]),
    ]),
    el("div", { class: "stack", style: { gap: "6px" } }, [
      el("strong", { class: "small" }, "About the Role"),
      el("p", { class: "small", style: { margin: "0", whiteSpace: "pre-wrap" } }, job.description),
    ]),
    job.responsibilities
      ? el("div", { class: "stack", style: { gap: "6px" } }, [
          el("strong", { class: "small" }, "Responsibilities"),
          el("p", { class: "small", style: { margin: "0", whiteSpace: "pre-wrap" } }, job.responsibilities),
        ])
      : null,
    job.skills && job.skills.length
      ? el("div", { class: "stack", style: { gap: "6px" } }, [
          el("strong", { class: "small" }, "Required Skills"),
          el("div", { class: "skill-chips" }, job.skills.map((s) => el("span", { class: "chip" }, s))),
        ])
      : null,
    job.deadline ? el("div", { class: "xs muted" }, `Application deadline: ${job.deadline}`) : null,
  ]);
}

function renderJobsView(main) {
  const typeSelect = el("select", {
    value: state.jobFilters.job_type,
    onchange: async (e) => {
      state.jobFilters.job_type = e.target.value;
      await loadJobs();
      renderCurrentView();
    },
  }, ["All", "Full-time", "Internship", "Part-time", "Contract"].map((t) =>
    el("option", { value: t, selected: state.jobFilters.job_type === t }, `Type: ${t}`)
  ));

  const modeSelect = el("select", {
    value: state.jobFilters.work_mode,
    onchange: async (e) => {
      state.jobFilters.work_mode = e.target.value;
      await loadJobs();
      renderCurrentView();
    },
  }, ["All", "Remote", "Hybrid", "Onsite"].map((m) =>
    el("option", { value: m, selected: state.jobFilters.work_mode === m }, `Mode: ${m}`)
  ));

  const filterBar = el("div", { class: "filters-bar card card-tight" }, [
    typeSelect,
    modeSelect,
    state.user
      ? el("button", {
          type: "button",
          class: `btn btn-sm ${state.jobFilters.savedOnly ? "btn-primary" : "btn-ghost"}`,
          onclick: () => {
            state.jobFilters.savedOnly = !state.jobFilters.savedOnly;
            renderCurrentView();
          },
        }, state.jobFilters.savedOnly ? "Showing Saved ✓" : "Saved Only")
      : null,
    el("span", { class: "xs muted", style: { marginLeft: "auto" } },
      `${state.jobs.filter((j) => !state.jobFilters.savedOnly || j.is_saved).length} verified position(s)`),
  ]);

  main.appendChild(filterBar);

  const visibleJobs = state.jobs.filter((j) => !state.jobFilters.savedOnly || j.is_saved);
  if (visibleJobs.length === 0) {
    main.appendChild(el("div", { class: "card muted" }, "No jobs match your current filters."));
    return;
  }

  if (!visibleJobs.some((j) => j.id === state.selectedJobId)) {
    state.selectedJobId = visibleJobs[0].id;
  }

  const split = el("div", { class: "jobs-split" });
  const listCol = el("div", { class: "job-list" });
  const detailCol = el("div", { class: "job-detail-pane" });

  for (const job of visibleJobs) {
    const isSelected = job.id === state.selectedJobId;
    listCol.appendChild(
      el("div", {
        class: `card job-card ${isSelected ? "selected" : ""}`,
        onclick: () => {
          state.selectedJobId = job.id;
          if (isMobileViewport()) {
            openModal(buildJobDetailCard(job, true), true);
          } else {
            renderCurrentView();
          }
        },
      }, [
        el("div", { class: "row-between wrap" }, [
          el("div", { class: "row" }, [
            el("div", { class: "company-logo", style: { background: job.company.logo_color } }, initials(job.company.name)),
            el("div", {}, [
              el("div", { style: { fontWeight: "700" } }, job.title),
              el("div", { class: "small muted" }, `${job.company.name} • ${job.location}`),
            ]),
          ]),
          job.has_applied ? el("span", { class: "badge badge-verified" }, "Applied ✓") : null,
        ]),
        el("div", { class: "row wrap", style: { marginTop: "10px", gap: "6px" } }, [
          el("span", { class: "badge badge-verified" }, `✓ HR ${job.posted_by.office_id}`),
          el("span", { class: "badge badge-primary" }, job.job_type),
          el("span", { class: "badge badge-neutral" }, job.work_mode),
          el("span", { class: "xs muted", style: { marginLeft: "auto" } }, formatSalary(job)),
        ]),
      ])
    );
  }

  const activeJob = visibleJobs.find((j) => j.id === state.selectedJobId) || visibleJobs[0];
  detailCol.appendChild(buildJobDetailCard(activeJob, false));
  split.append(listCol, detailCol);
  main.appendChild(split);
}

/* ---- View: Verified Companies ---- */
function renderCompaniesView(main) {
  main.appendChild(
    el("div", { class: "section-header" }, [
      el("div", {}, [
        el("h2", { class: "section-title" }, "Verified Companies & Genuine Information"),
        el("div", { class: "muted small" },
          "Every company displays its legal registration ID, verified domain ownership, and verified HR Office IDs."),
      ]),
    ])
  );

  if (state.companies.length === 0) {
    main.appendChild(el("div", { class: "card muted" }, "No companies match your search."));
    return;
  }

  const grid = el("div", { class: "companies-grid" });
  for (const c of state.companies) {
    grid.appendChild(
      el("div", { class: "card stack", style: { gap: "10px" } }, [
        el("div", { class: "row-between" }, [
          el("div", { class: "row" }, [
            el("div", { class: "company-logo", style: { background: c.logo_color } }, initials(c.name)),
            el("div", {}, [
              el("div", { style: { fontWeight: "700" } }, c.name),
              el("div", { class: "xs muted" }, `${c.industry} • ${c.company_size}`),
            ]),
          ]),
          el("span", { class: `badge ${c.is_verified ? "badge-verified" : "badge-warning"}` },
            c.is_verified ? "✓ Verified" : "Pending"),
        ]),
        el("p", { class: "small muted", style: { margin: "0" } }, c.about.slice(0, 140) + (c.about.length > 140 ? "..." : "")),
        el("div", { class: "trust-box" }, [
          el("div", { class: "trust-row" }, [el("span", {}, "Registration ID"), el("strong", {}, c.registration_id)]),
          el("div", { class: "trust-row" }, [el("span", {}, "Official Domain"), el("strong", {}, `@${c.domain}`)]),
          el("div", { class: "trust-row" }, [el("span", {}, "Headquarters"), el("strong", {}, c.headquarters)]),
          el("div", { class: "trust-row" }, [el("span", {}, "Verified HRs"), el("strong", {}, String(c.verified_hrs_count || 0))]),
        ]),
        el("div", { class: "row-between" }, [
          el("span", { class: "small", style: { fontWeight: "700" } }, `${c.open_jobs_count || 0} open job(s)`),
          el("button", {
            type: "button",
            class: "btn btn-outline btn-sm",
            onclick: () => openCompanyDetailModal(c.id),
          }, "Inspect Genuine Info"),
        ]),
      ])
    );
  }
  main.appendChild(grid);
}

/* ---- View: Workspace (Student Applications / HR Studio) ---- */
function renderWorkspaceView(main) {
  if (!state.user) {
    main.appendChild(
      el("div", { class: "card stack", style: { textAlign: "center", padding: "32px 20px" } }, [
        el("h2", { style: { margin: "0" } }, "Sign in to access your workspace"),
        el("p", { class: "muted small", style: { margin: "0" } },
          "Students & General job seekers track applications and saved jobs. Verified HR teams post jobs and review applicants."),
        el("div", { class: "row wrap", style: { justifyContent: "center" } }, [
          el("button", { type: "button", class: "btn btn-primary", onclick: () => openAuthModal("candidate", "login") }, "Student / General Login"),
          el("button", { type: "button", class: "btn btn-verified", onclick: () => openAuthModal("hr", "login") }, "HR Office ID Login"),
        ]),
      ])
    );
    return;
  }

  if (state.user.role === "hr") {
    renderHrStudio(main);
  } else {
    renderCandidateWorkspace(main);
  }
}

function renderCandidateWorkspace(main) {
  const tab = state.workspaceTab === "saved" ? "saved" : "applications";
  main.appendChild(
    el("div", { class: "sub-tabs" }, [
      el("button", {
        type: "button",
        class: `sub-tab ${tab === "applications" ? "active" : ""}`,
        onclick: () => { state.workspaceTab = "applications"; renderCurrentView(); },
      }, `My Applications (${state.applications.length})`),
      el("button", {
        type: "button",
        class: `sub-tab ${tab === "saved" ? "active" : ""}`,
        onclick: () => { state.workspaceTab = "saved"; renderCurrentView(); },
      }, `Saved Jobs (${state.savedJobs.length})`),
    ])
  );

  if (tab === "applications") {
    if (state.applications.length === 0) {
      main.appendChild(
        el("div", { class: "card stack" }, [
          el("div", { class: "muted" }, "You haven't applied to any verified jobs yet."),
          el("button", { type: "button", class: "btn btn-primary btn-sm", style: { alignSelf: "flex-start" }, onclick: () => setView("jobs") }, "Browse Jobs"),
        ])
      );
      return;
    }
    const list = el("div", { class: "stack" });
    for (const app of state.applications) {
      const badgeClass = app.status === "Rejected"
        ? "badge-danger"
        : (app.status === "Shortlisted" || app.status === "Interview Scheduled" || app.status === "Hired")
          ? "badge-verified"
          : "badge-primary";
      list.appendChild(
        el("div", { class: "card stack", style: { gap: "8px" } }, [
          el("div", { class: "row-between wrap" }, [
            el("div", {}, [
              el("div", { style: { fontWeight: "700" } }, app.job_title),
              el("div", { class: "small muted" }, `${app.company_name} (@${app.company_domain}) • ${app.job_type} • ${app.work_mode}`),
            ]),
            el("span", { class: `badge ${badgeClass}` }, app.status),
          ]),
          app.cover_note ? el("div", { class: "small" }, [el("strong", {}, "Your Note: "), app.cover_note]) : null,
          app.hr_note ? el("div", { class: "alert alert-info small" }, [el("strong", {}, "HR Feedback: "), app.hr_note]) : null,
          el("div", { class: "xs muted" }, `Applied ${formatDate(app.created_at)} • Updated ${formatDate(app.updated_at)}`),
        ])
      );
    }
    main.appendChild(list);
  } else {
    if (state.savedJobs.length === 0) {
      main.appendChild(el("div", { class: "card muted" }, "No saved jobs yet. Click 'Save Job' on any listing."));
      return;
    }
    const list = el("div", { class: "stack" });
    for (const job of state.savedJobs) {
      list.appendChild(
        el("div", { class: "card row-between wrap" }, [
          el("div", {}, [
            el("div", { style: { fontWeight: "700" } }, job.title),
            el("div", { class: "small muted" }, `${job.company.name} • ${job.location} • ${formatSalary(job)}`),
          ]),
          el("div", { class: "row" }, [
            el("button", {
              type: "button",
              class: "btn btn-primary btn-sm",
              onclick: () => openApplyModal(job),
              disabled: job.has_applied,
            }, job.has_applied ? "Applied ✓" : "Apply"),
            el("button", {
              type: "button",
              class: "btn btn-ghost btn-sm",
              onclick: () => { state.selectedJobId = job.id; setView("jobs"); },
            }, "Inspect"),
          ]),
        ])
      );
    }
    main.appendChild(list);
  }
}

function renderHrStudio(main) {
  const company = state.user.company;
  main.appendChild(
    el("div", { class: "card row-between wrap", style: { marginBottom: "14px" } }, [
      el("div", {}, [
        el("h2", { class: "section-title" }, `HR Studio — ${company ? company.name : "Company"}`),
        el("div", { class: "small muted" }, `Office ID: ${state.user.office_id} • Corporate Email: ${state.user.email}`),
      ]),
      state.user.office_verified
        ? el("span", { class: "badge badge-verified" }, "✓ Verified Office ID Active")
        : el("button", { type: "button", class: "btn btn-verified btn-sm", onclick: openOfficeVerificationModal }, "Verify Office ID Now"),
    ])
  );

  if (!state.user.office_verified) {
    main.appendChild(
      el("div", { class: "alert alert-warning" },
        "Verify your 6-digit official corporate email code to unlock posting verified jobs, reviewing candidates, and editing company info.")
    );
    return;
  }

  const tab = ["jobs", "post", "company"].includes(state.workspaceTab) ? state.workspaceTab : "jobs";
  main.appendChild(
    el("div", { class: "sub-tabs" }, [
      el("button", {
        type: "button",
        class: `sub-tab ${tab === "jobs" ? "active" : ""}`,
        onclick: () => { state.workspaceTab = "jobs"; renderCurrentView(); },
      }, `Manage Jobs & Applicants (${state.hrJobs.length})`),
      el("button", {
        type: "button",
        class: `sub-tab ${tab === "post" ? "active" : ""}`,
        onclick: () => { state.workspaceTab = "post"; renderCurrentView(); },
      }, "+ Post Verified Job"),
      el("button", {
        type: "button",
        class: `sub-tab ${tab === "company" ? "active" : ""}`,
        onclick: () => { state.workspaceTab = "company"; renderCurrentView(); },
      }, "Genuine Company Info"),
    ])
  );

  if (tab === "post") {
    main.appendChild(buildHrPostJobForm());
    return;
  }
  if (tab === "company") {
    main.appendChild(buildHrEditCompanyForm(company));
    return;
  }

  // Manage Jobs & Applicants
  if (state.hrJobs.length === 0) {
    main.appendChild(el("div", { class: "card muted" }, "No jobs posted by your company yet. Switch to '+ Post Verified Job'."));
    return;
  }

  const grid = el("div", { class: "two-col-grid", style: { alignItems: "start" } });
  const jobsList = el("div", { class: "stack" });
  for (const job of state.hrJobs) {
    const selected = job.id === state.selectedHrJobId;
    jobsList.appendChild(
      el("div", {
        class: `card job-card ${selected ? "selected" : ""}`,
        onclick: async () => {
          state.selectedHrJobId = job.id;
          await loadHrApplicants(job.id);
          renderCurrentView();
        },
      }, [
        el("div", { class: "row-between wrap" }, [
          el("strong", {}, job.title),
          el("span", { class: `badge ${job.status === "open" ? "badge-verified" : "badge-neutral"}` }, job.status.toUpperCase()),
        ]),
        el("div", { class: "xs muted", style: { marginTop: "4px" } }, `${job.job_type} • ${job.work_mode} • ${job.location}`),
        el("div", { class: "row-between", style: { marginTop: "10px" } }, [
          el("span", { class: "small", style: { fontWeight: "700" } }, `${job.applicant_count} applicant(s)`),
          el("button", {
            type: "button",
            class: "btn btn-ghost btn-sm",
            onclick: async (e) => {
              e.stopPropagation();
              const nextStatus = job.status === "open" ? "closed" : "open";
              await apiFetch(`/api/jobs/${job.id}`, { method: "PATCH", body: { status: nextStatus } });
              showToast(`Job marked ${nextStatus}.`, "info");
              await loadHrJobs();
              await loadJobs();
              renderCurrentView();
            },
          }, job.status === "open" ? "Close Job" : "Reopen Job"),
        ]),
      ])
    );
  }

  const applicantsPanel = el("div", { class: "card stack" });
  const currentHrJob = state.hrJobs.find((j) => j.id === state.selectedHrJobId);
  applicantsPanel.appendChild(
    el("strong", {}, currentHrJob ? `Applicants for: ${currentHrJob.title}` : "Select a job to review applicants")
  );
  if (currentHrJob && state.hrApplicants.length === 0) {
    applicantsPanel.appendChild(el("div", { class: "muted small" }, "No applicants yet for this listing."));
  } else if (currentHrJob) {
    for (const item of state.hrApplicants) {
      const a = item.applicant;
      const statusSel = el("select", {}, [
        "Submitted", "Under Review", "Shortlisted", "Interview Scheduled", "Hired", "Rejected",
      ].map((st) => el("option", { value: st, selected: item.status === st }, st)));
      const noteInput = el("input", { type: "text", value: item.hr_note || "", placeholder: "Optional feedback note for candidate..." });

      applicantsPanel.appendChild(
        el("div", { class: "card card-tight stack", style: { background: "var(--surface-alt)", gap: "8px" } }, [
          el("div", { class: "row-between wrap" }, [
            el("div", {}, [
              el("strong", {}, a.full_name),
              el("div", { class: "xs muted" }, `${a.role === "student" ? "Student" : "Professional"} • ${a.institution_or_title} • ${a.email}`),
            ]),
            el("span", { class: "badge badge-primary" }, item.status),
          ]),
          a.skills.length ? el("div", { class: "skill-chips" }, a.skills.map((s) => el("span", { class: "chip" }, s))) : null,
          item.cover_note ? el("div", { class: "small" }, [el("strong", {}, "Cover Note: "), item.cover_note]) : null,
          el("div", { class: "form-row-2" }, [statusSel, noteInput]),
          el("button", {
            type: "button",
            class: "btn btn-primary btn-sm",
            style: { alignSelf: "flex-start" },
            onclick: async () => {
              try {
                await apiFetch(`/api/hr/applications/${item.application_id}`, {
                  method: "PATCH",
                  body: { status: statusSel.value, hr_note: noteInput.value.trim() },
                });
                showToast("Application status updated!", "success");
                await loadHrApplicants(currentHrJob.id);
                renderCurrentView();
              } catch (err) {
                showToast(err.message, "error");
              }
            },
          }, "Update Decision"),
        ])
      );
    }
  }

  grid.append(jobsList, applicantsPanel);
  main.appendChild(grid);
}

function buildHrPostJobForm() {
  const title = el("input", { type: "text", required: true, placeholder: "e.g., Junior Backend Engineer" });
  const dept = el("input", { type: "text", required: true, placeholder: "e.g., Core Platform" });
  const jobType = el("select", {}, ["Full-time", "Internship", "Part-time", "Contract"].map((t) => el("option", { value: t }, t)));
  const workMode = el("select", {}, ["Hybrid", "Remote", "Onsite"].map((m) => el("option", { value: m }, m)));
  const location = el("input", { type: "text", required: true, placeholder: "e.g., Bengaluru, India or Remote" });
  const expLevel = el("input", { type: "text", value: "Entry Level", placeholder: "Student / Entry / Mid-Senior" });
  const salMin = el("input", { type: "number", min: 0, value: 60000 });
  const salMax = el("input", { type: "number", min: 0, value: 90000 });
  const skills = el("input", { type: "text", placeholder: "Python, SQL, REST APIs" });
  const deadline = el("input", { type: "date" });
  const desc = el("textarea", { rows: 4, required: true, placeholder: "Describe the role, team, and expectations..." });
  const resp = el("textarea", { rows: 3, placeholder: "Bullet points of responsibilities..." });

  return el("form", {
    class: "card form-grid",
    onsubmit: async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/jobs", {
          method: "POST",
          body: {
            title: title.value.trim(),
            department: dept.value.trim(),
            job_type: jobType.value,
            work_mode: workMode.value,
            location: location.value.trim(),
            experience_level: expLevel.value.trim(),
            salary_min: Number(salMin.value || 0),
            salary_max: Number(salMax.value || 0),
            skills: skills.value,
            deadline: deadline.value,
            description: desc.value.trim(),
            responsibilities: resp.value.trim(),
          },
        });
        showToast("Verified job published!", "success");
        state.workspaceTab = "jobs";
        await refreshAllData();
      } catch (err) {
        showToast(err.message, "error");
      }
    },
  }, [
    el("h3", { style: { margin: "0" } }, "Publish a Verified Job Opening"),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Job Title *"), title]),
      el("div", { class: "field" }, [el("label", {}, "Department *"), dept]),
    ]),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Job Type *"), jobType]),
      el("div", { class: "field" }, [el("label", {}, "Work Mode *"), workMode]),
    ]),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Location *"), location]),
      el("div", { class: "field" }, [el("label", {}, "Experience Level"), expLevel]),
    ]),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Min Salary (USD/yr)"), salMin]),
      el("div", { class: "field" }, [el("label", {}, "Max Salary (USD/yr)"), salMax]),
    ]),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Skills (comma separated)"), skills]),
      el("div", { class: "field" }, [el("label", {}, "Application Deadline"), deadline]),
    ]),
    el("div", { class: "field" }, [el("label", {}, "Role Description *"), desc]),
    el("div", { class: "field" }, [el("label", {}, "Responsibilities"), resp]),
    el("button", { type: "submit", class: "btn btn-verified" }, "Publish Verified Job"),
  ]);
}

function buildHrEditCompanyForm(company) {
  if (!company) return el("div", { class: "card muted" }, "No company record found.");
  const industry = el("input", { type: "text", required: true, value: company.industry });
  const size = el("input", { type: "text", required: true, value: company.company_size });
  const hq = el("input", { type: "text", required: true, value: company.headquarters });
  const website = el("input", { type: "text", required: true, value: company.website });
  const about = el("textarea", { rows: 4, required: true, value: company.about });

  return el("form", {
    class: "card form-grid",
    onsubmit: async (e) => {
      e.preventDefault();
      try {
        await apiFetch(`/api/companies/${company.id}`, {
          method: "PUT",
          body: {
            industry: industry.value.trim(),
            company_size: size.value.trim(),
            headquarters: hq.value.trim(),
            website: website.value.trim(),
            about: about.value.trim(),
          },
        });
        showToast("Genuine company info updated!", "success");
        await refreshAllData();
      } catch (err) {
        showToast(err.message, "error");
      }
    },
  }, [
    el("h3", { style: { margin: "0" } }, `Genuine Company Profile — ${company.name}`),
    el("div", { class: "trust-box" }, [
      el("div", { class: "trust-row" }, [el("span", {}, "Locked Legal Registration ID"), el("strong", {}, company.registration_id)]),
      el("div", { class: "trust-row" }, [el("span", {}, "Locked Verified Domain"), el("strong", {}, `@${company.domain}`)]),
    ]),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Industry *"), industry]),
      el("div", { class: "field" }, [el("label", {}, "Company Size *"), size]),
    ]),
    el("div", { class: "form-row-2" }, [
      el("div", { class: "field" }, [el("label", {}, "Headquarters *"), hq]),
      el("div", { class: "field" }, [el("label", {}, "Official Website *"), website]),
    ]),
    el("div", { class: "field" }, [el("label", {}, "Genuine Company Overview *"), about]),
    el("button", { type: "submit", class: "btn btn-primary" }, "Save Company Information"),
  ]);
}

/* ---- View: Profile ---- */
function renderProfileView(main) {
  if (!state.user) {
    main.appendChild(
      el("div", { class: "card stack", style: { textAlign: "center", padding: "32px 20px" } }, [
        el("h2", { style: { margin: "0" } }, "Your VeriHire Profile"),
        el("p", { class: "muted small", style: { margin: "0" } }, "Sign in to view and manage your Student, General, or Verified HR profile."),
        el("div", { class: "row wrap", style: { justifyContent: "center" } }, [
          el("button", { type: "button", class: "btn btn-primary", onclick: () => openAuthModal("candidate", "login") }, "Student / General Login"),
          el("button", { type: "button", class: "btn btn-verified", onclick: () => openAuthModal("hr", "login") }, "HR Office ID Login"),
        ]),
      ])
    );
    return;
  }

  const u = state.user;
  const fullName = el("input", { type: "text", required: true, value: u.full_name });
  const headline = el("input", { type: "text", value: u.headline || "" });
  const inst = el("input", { type: "text", value: u.institution_or_title || "" });
  const location = el("input", { type: "text", value: u.location || "" });
  const skills = el("input", { type: "text", value: (u.skills || []).join(", ") });
  const resumeUrl = el("input", { type: "text", value: u.resume_url || "", placeholder: "https://..." });
  const bio = el("textarea", { rows: 3, value: u.bio || "" });

  main.appendChild(
    el("div", { class: "stack" }, [
      el("div", { class: "card row-between wrap" }, [
        el("div", { class: "row" }, [
          el("div", { class: "avatar avatar-lg" }, initials(u.full_name)),
          el("div", {}, [
            el("h2", { style: { margin: "0" } }, u.full_name),
            el("div", { class: "small muted" }, u.email),
            u.role === "hr"
              ? el("span", { class: `badge ${u.office_verified ? "badge-verified" : "badge-warning"}` },
                  u.office_verified ? `✓ Verified Office ID: ${u.office_id}` : `Pending Office ID: ${u.office_id}`)
              : el("span", { class: "badge badge-primary" }, u.role === "student" ? "Student Account" : "General Account"),
          ]),
        ]),
      ]),
      el("form", {
        class: "card form-grid",
        onsubmit: async (e) => {
          e.preventDefault();
          try {
            const res = await apiFetch("/api/profile", {
              method: "PUT",
              body: {
                full_name: fullName.value.trim(),
                headline: headline.value.trim(),
                institution_or_title: inst.value.trim(),
                location: location.value.trim(),
                skills: skills.value,
                resume_url: resumeUrl.value.trim(),
                bio: bio.value.trim(),
              },
            });
            state.user = res.user;
            showToast("Profile updated!", "success");
            renderTopbarAuth();
            renderCurrentView();
          } catch (err) {
            showToast(err.message, "error");
          }
        },
      }, [
        el("h3", { style: { margin: "0" } }, "Edit Profile"),
        el("div", { class: "form-row-2" }, [
          el("div", { class: "field" }, [el("label", {}, "Full Name *"), fullName]),
          el("div", { class: "field" }, [el("label", {}, "Headline"), headline]),
        ]),
        el("div", { class: "form-row-2" }, [
          el("div", { class: "field" }, [
            el("label", {}, u.role === "hr" ? "Official Designation" : u.role === "student" ? "University / College" : "Current Role"),
            inst,
          ]),
          el("div", { class: "field" }, [el("label", {}, "Location"), location]),
        ]),
        el("div", { class: "form-row-2" }, [
          el("div", { class: "field" }, [el("label", {}, "Skills (comma separated)"), skills]),
          el("div", { class: "field" }, [el("label", {}, "Portfolio / Resume URL"), resumeUrl]),
        ]),
        el("div", { class: "field" }, [el("label", {}, "Bio"), bio]),
        el("button", { type: "submit", class: "btn btn-primary", style: { alignSelf: "flex-start" } }, "Save Profile"),
      ]),
    ])
  );
}

/* ---- Data Loading ---- */
async function loadMe() {
  const res = await apiFetch("/api/auth/me");
  state.user = res.user;
}

async function loadCompanies() {
  const q = encodeURIComponent(state.searchQuery);
  const res = await apiFetch(`/api/companies?q=${q}`);
  state.companies = res.companies || [];
}

async function loadJobs() {
  const params = new URLSearchParams();
  if (state.searchQuery) params.set("q", state.searchQuery);
  if (state.jobFilters.job_type !== "All") params.set("job_type", state.jobFilters.job_type);
  if (state.jobFilters.work_mode !== "All") params.set("work_mode", state.jobFilters.work_mode);
  const res = await apiFetch(`/api/jobs?${params.toString()}`);
  state.jobs = res.jobs || [];
}

async function loadPosts() {
  const res = await apiFetch("/api/posts");
  state.posts = res.posts || [];
}

async function loadCandidateWorkspaceData() {
  if (!state.user || state.user.role === "hr") return;
  const [appsRes, savedRes] = await Promise.all([
    apiFetch("/api/applications"),
    apiFetch("/api/saved-jobs"),
  ]);
  state.applications = appsRes.applications || [];
  state.savedJobs = savedRes.jobs || [];
}

async function loadHrJobs() {
  if (!state.user || state.user.role !== "hr") return;
  const res = await apiFetch("/api/hr/jobs");
  state.hrJobs = res.jobs || [];
  if (state.hrJobs.length > 0) {
    if (!state.hrJobs.some((j) => j.id === state.selectedHrJobId)) {
      state.selectedHrJobId = state.hrJobs[0].id;
    }
    await loadHrApplicants(state.selectedHrJobId);
  } else {
    state.selectedHrJobId = null;
    state.hrApplicants = [];
  }
}

async function loadHrApplicants(jobId) {
  if (!jobId) {
    state.hrApplicants = [];
    return;
  }
  const res = await apiFetch(`/api/hr/jobs/${jobId}/applicants`);
  state.hrApplicants = res.applicants || [];
}

async function refreshAllData() {
  await Promise.all([loadCompanies(), loadJobs(), loadPosts()]);
  if (state.user) {
    if (state.user.role === "hr") {
      await loadHrJobs();
    } else {
      await loadCandidateWorkspaceData();
    }
  }
  renderTopbarAuth();
  renderCurrentView();
}

function setView(viewName) {
  state.view = viewName;
  updateActiveNavTabs();
  renderCurrentView();
}

function renderCurrentView() {
  const main = document.getElementById("main-content");
  main.innerHTML = "";
  updateActiveNavTabs();
  if (state.view === "feed") renderFeedView(main);
  else if (state.view === "jobs") renderJobsView(main);
  else if (state.view === "companies") renderCompaniesView(main);
  else if (state.view === "workspace") renderWorkspaceView(main);
  else if (state.view === "profile") renderProfileView(main);
}

/* ---- Boot ---- */
document.addEventListener("DOMContentLoaded", async () => {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  document.getElementById("brand-home-btn").addEventListener("click", () => setView("feed"));
  document.querySelectorAll(".nav-tab, .mobile-tab").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });

  const previewBtn = document.getElementById("device-preview-btn");
  previewBtn.addEventListener("click", () => {
    state.mobilePreview = !state.mobilePreview;
    document.body.classList.toggle("mobile-preview", state.mobilePreview);
    previewBtn.textContent = state.mobilePreview ? "🖥 Website View" : "📱 Mobile App View";
    renderCurrentView();
  });

  let searchTimer = null;
  document.getElementById("global-search").addEventListener("input", (e) => {
    state.searchQuery = e.target.value.trim();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      await Promise.all([loadJobs(), loadCompanies()]);
      if (state.view === "feed") setView("jobs");
      else renderCurrentView();
    }, 220);
  });

  try {
    await loadMe();
    await refreshAllData();
  } catch (err) {
    showToast("Failed to load VeriHire data: " + err.message, "error");
  }
});
