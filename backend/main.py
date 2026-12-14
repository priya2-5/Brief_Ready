"""BriefReady API - FastAPI backend."""
import re
import hashlib
import json
import secrets
import sqlite3
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator
from typing import Optional, Literal

from . import ai
from .db import get_db, init_db

app = FastAPI(title="BriefReady")
init_db()

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

# Used when Gemini is unavailable, so task planning still works manually.
FALLBACK_TASKS = [
    {"title": "Review requirements", "description": "", "priority": "high", "est_hours": 2},
    {"title": "Plan and design", "description": "", "priority": "high", "est_hours": 6},
    {"title": "Build deliverables", "description": "", "priority": "medium", "est_hours": 12},
    {"title": "Test and revise", "description": "", "priority": "medium", "est_hours": 4},
    {"title": "Deliver and invoice", "description": "", "priority": "low", "est_hours": 1},
]


# ---------- Helpers ----------

def make_hash(password: str) -> str:
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${digest}"


def check_hash(password: str, stored: str) -> bool:
    salt, digest = stored.split("$")
    attempt = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return secrets.compare_digest(attempt, digest)


def current_user(authorization: str = Header(default=""), db=Depends(get_db)):
    token = authorization.removeprefix("Bearer ").strip()
    user = db.execute("SELECT * FROM users WHERE token = ?", (token,)).fetchone() if token else None
    if user is None:
        raise HTTPException(401, "Please log in")
    return user


def own_project(db, project_id: int, user):
    row = db.execute("SELECT * FROM projects WHERE id = ? AND user_id = ?", (project_id, user["id"])).fetchone()
    if row is None:
        raise HTTPException(404, "Project not found")
    return row


def own_task(db, task_id: int, user):
    row = db.execute(
        "SELECT t.* FROM tasks t JOIN projects p ON p.id = t.project_id WHERE t.id = ? AND p.user_id = ?",
        (task_id, user["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Task not found")
    return row

def own_client(db, client_id: int, user):
    row = db.execute(
        "SELECT * FROM clients WHERE id = ? AND user_id = ?",
        (client_id, user["id"])
    ).fetchone()

    if row is None:
        raise HTTPException(404, "Client not found")

    return row

def validate_parent_task(db, parent_id, project_id, task_id=None):
    if parent_id is None:
        return

    if parent_id == task_id:
        raise HTTPException(400, "A task cannot be its own parent")

    parent = db.execute(
        "SELECT * FROM tasks WHERE id = ? AND project_id = ?",
        (parent_id, project_id)
    ).fetchone()

    if parent is None:
        raise HTTPException(400, "Parent task must belong to the same project")

    current_id = parent["parent_id"]

    while current_id is not None:
        if current_id == task_id:
            raise HTTPException(400, "Circular task relationship is not allowed")

        row = db.execute(
            "SELECT parent_id FROM tasks WHERE id = ?",
            (current_id,)
        ).fetchone()

        if row is None:
            break

        current_id = row["parent_id"]


def own_payment(db, payment_id: int, user):
    row = db.execute(
        "SELECT pay.* FROM payments pay JOIN projects pr ON pr.id = pay.project_id "
        "WHERE pay.id = ? AND pr.user_id = ?",
        (payment_id, user["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Payment not found")
    return row


def payment_view(p: dict) -> dict:
    paid = p["amount_paid"] or 0
    if paid >= p["amount"]:
        status = "paid"
    elif paid > 0:
        status = "partly paid"
    else:
        status = "unpaid"
    p["status"] = status
    p["outstanding"] = round(p["amount"] - paid, 2)
    p["overdue"] = status != "paid" and bool(p["due_date"]) and p["due_date"] < date.today().isoformat()
    return p



def generate_basic_brief(request_text: str) -> dict:
    """Analyse client requirements using built-in Python logic."""

    text = (request_text or "").strip()

    if not text:
        return {
            "confirmed": [],
            "unclear": [],
            "questions": []
        }

    # 1. Remove greetings without damaging actual request words
    greeting_pattern = re.compile(
        r"^(?:hi|hello|hey)\b"
        r"(?:\s+there\b|\s+[A-Za-z][A-Za-z'-]*(?=\s*[,!:\-]))?"
        r"\s*[,!:\-]*\s*",
        re.IGNORECASE
    )

    # Remove "this is [name]" only at the beginning
    name_intro_pattern = re.compile(
        r"^this\s+is\s+(?!a\b|an\b|the\b|important\b|"
        r"my\b|our\b|your\b|some\b|very\b|really\b|"
        r"just\b|going\b|not\b)"
        r"[A-Za-z][A-Za-z'-]*\s*[,!:\-]*\s*",
        re.IGNORECASE
    )

    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    cleaned_sentences = []

    for index, sentence in enumerate(sentences):
        sentence = sentence.strip()

        if index == 0:
            previous = None

            while sentence and sentence != previous:
                previous = sentence
                sentence = greeting_pattern.sub("", sentence, count=1).strip()
                sentence = name_intro_pattern.sub("", sentence, count=1).strip()

        # Remove spaces before punctuation
        sentence = re.sub(r"\s+([,.!?;:])", r"\1", sentence)
        sentence = sentence.strip()

        if sentence:
            cleaned_sentences.append(sentence)

    sentences = cleaned_sentences
    text = " ".join(sentences)
    lower_text = text.lower()

    confirmed = []
    unclear = []
    questions = []

    def add_issue(item, question):
        if item not in unclear:
            unclear.append(item)
            questions.append(question)

    # 2. Identify confirmed requirements using whole words
    requirement_words = (
        "need", "want", "require", "should", "must", "include",
        "create", "build", "develop", "design", "website",
        "display", "showcase", "provide", "make"
    )

    for sentence in sentences:
        if len(sentence) > 12 and any(
            re.search(
                r"\b" + re.escape(word) + r"\b",
                sentence,
                re.IGNORECASE
            )
            for word in requirement_words
        ):
            confirmed.append(sentence)

    # 3. Identify vague words and preserve original phrases
    vague_words = [
        "asap", "quickly", "soon", "modern",
        "simple", "nice", "attractive", "good"
    ]

    urgent_word_found = False

    for word in vague_words:
        matches = re.finditer(
            r"\b" + re.escape(word) + r"\b",
            text,
            re.IGNORECASE
        )

        for match in matches:
            original_sentence = next(
                (
                    s for s in sentences
                    if re.search(
                        r"\b" + re.escape(match.group()) + r"\b",
                        s,
                        re.IGNORECASE
                    )
                ),
                match.group()
            )

            add_issue(
                f'The word "{match.group()}" is vague. '
                f'Original phrase: "{original_sentence}"',
                f'What exactly do you mean by "{match.group()}" in this project?'
            )

            if word in ("soon", "asap"):
                urgent_word_found = True

    # 4. Check budget
    if re.search(r"\bbudget\b", lower_text):

        budget_match = re.search(
            r"\bbudget\b.{0,30}?\d+(?:,\d{3})*(?:\.\d+)?"
            r"|\d+(?:,\d{3})*(?:\.\d+)?\s*.{0,20}\bbudget\b",
            lower_text
        )

        if not budget_match:
            add_issue(
                "Unclear: Budget is mentioned, but no amount is specified.",
                "What is the exact budget amount?"
            )

    else:
        add_issue(
            "Missing: No budget was mentioned.",
            "What is the budget for this project?"
        )

    # 5. Check deadline
    month = (
        r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|"
        r"may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
        r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    )

    date_pattern = (
        r"\b\d{4}-\d{2}-\d{2}\b"
        r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:" + month + r")\b"
        r"|\b(?:" + month + r")\s+\d{1,2}(?:st|nd|rd|th)?\b"
        r"|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"
    )

    has_date = re.search(date_pattern, lower_text)

    deadline_mentioned = bool(
        re.search(r"\b(deadline|due|before)\b", lower_text)
        or re.search(
            r"\bby\s+(?:\d|next|tomorrow|today|monday|tuesday|"
            r"wednesday|thursday|friday|saturday|sunday|the\s+end|"
            + month + r")\b",
            lower_text
        )
        or re.search(r"\bnext\s+week\b", lower_text)
        or urgent_word_found
    )

    if deadline_mentioned and not has_date:
        if not urgent_word_found:
            add_issue(
                "Unclear: A deadline is mentioned, but no exact date is given.",
                "What is the exact deadline date?"
            )

    elif not deadline_mentioned:
        add_issue(
            "Missing: No deadline was mentioned.",
            "When should this project be completed?"
        )

    # 6. Return the analysis
    return {
        "confirmed": confirmed,
        "unclear": unclear,
        "questions": questions
    }



# ---------- Request models ----------

class Register(BaseModel):
    name: str
    email: str
    password: str


class Login(BaseModel):
    email: str
    password: str


class Profile(BaseModel):
    name: str
    work_days: int = Field(default=5, ge=1, le=7)
    hours_per_day: float = Field(default=6, gt=0, le=24)


class ClientIn(BaseModel):
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    company: Optional[str] = None
    notes: Optional[str] = None


class ProjectIn(BaseModel):
    client_id: Optional[int] = None
    title: str
    description: Optional[str] = None
    deadline: Optional[str] = None  # YYYY-MM-DD
    budget: Optional[float] = Field(default=None, ge=0)
    status: str = "active"
    original_request: Optional[str] = None


class BriefIn(BaseModel):
    confirmed: list[str] = []
    unclear: list[str] = []
    questions: list[str] = []


class TaskIn(BaseModel):
    title: str
    description: Optional[str] = None

    priority: Literal["low", "medium", "high"] = "medium"
    status: Literal["todo", "doing", "done"] = "todo"

    parent_id: Optional[int] = None
    start_date: Optional[str] = None
    due_date: Optional[str] = None

    est_hours: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_date and self.due_date:
            if self.start_date > self.due_date:
                raise ValueError(
                    "Start date cannot be after due date"
                )
        return self


class PaymentIn(BaseModel):
    label: str
    amount: float = Field(gt=0)
    amount_paid: float = Field(default=0, ge=0)
    due_date: Optional[str] = None

    @model_validator(mode="after")
    def check_payment(self):
        if self.amount_paid > self.amount:
            raise ValueError(
                "Paid amount cannot exceed total amount"
            )
        return self


# ---------- Auth and profile ----------

@app.post("/api/register")
def register(data: Register, db=Depends(get_db)):
    if len(data.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    token = secrets.token_urlsafe(24)
    try:
        db.execute(
            "INSERT INTO users (name, email, password_hash, token) VALUES (?, ?, ?, ?)",
            (data.name, data.email.lower(), make_hash(data.password), token),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Email already registered")
    return {"token": token, "name": data.name}


@app.post("/api/login")
def login(data: Login, db=Depends(get_db)):
    user = db.execute("SELECT * FROM users WHERE email = ?", (data.email.lower(),)).fetchone()
    if user is None or not check_hash(data.password, user["password_hash"]):
        raise HTTPException(401, "Wrong email or password")
    token = secrets.token_urlsafe(24)
    db.execute("UPDATE users SET token = ? WHERE id = ?", (token, user["id"]))
    return {"token": token, "name": user["name"]}


@app.get("/api/profile")
def get_profile(user=Depends(current_user)):
    return {
        "name": user["name"],
        "email": user["email"],
        "work_days": user["work_days"],
        "hours_per_day": user["hours_per_day"],
    }


@app.put("/api/profile")
def update_profile(data: Profile, user=Depends(current_user), db=Depends(get_db)):
    db.execute(
        "UPDATE users SET name = ?, work_days = ?, hours_per_day = ? WHERE id = ?",
        (data.name, data.work_days, data.hours_per_day, user["id"]),
    )
    return {"ok": True}


# ---------- Clients ----------

@app.get("/api/clients")
def list_clients(user=Depends(current_user), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM clients WHERE user_id = ? ORDER BY name", (user["id"],))
    return [dict(r) for r in rows]


@app.post("/api/clients")
def add_client(data: ClientIn, user=Depends(current_user), db=Depends(get_db)):
    cur = db.execute(
        "INSERT INTO clients (user_id, name, email, phone, company, notes) VALUES (?, ?, ?, ?, ?, ?)",
        (user["id"], data.name, data.email, data.phone, data.company, data.notes),
    )
    return {"id": cur.lastrowid}


@app.put("/api/clients/{client_id}")
def update_client(client_id: int, data: ClientIn, user=Depends(current_user), db=Depends(get_db)):
    db.execute(
        "UPDATE clients SET name = ?, email = ?, phone = ?, company = ?, notes = ? WHERE id = ? AND user_id = ?",
        (data.name, data.email, data.phone, data.company, data.notes, client_id, user["id"]),
    )
    return {"ok": True}


@app.delete("/api/clients/{client_id}")
def delete_client(client_id: int, user=Depends(current_user), db=Depends(get_db)):
    db.execute("DELETE FROM clients WHERE id = ? AND user_id = ?", (client_id, user["id"]))
    return {"ok": True}


# ---------- Projects ----------

@app.get("/api/projects")
def list_projects(user=Depends(current_user), db=Depends(get_db)):
    rows = db.execute(
        "SELECT p.*, c.name AS client_name FROM projects p "
        "LEFT JOIN clients c ON c.id = p.client_id "
        "WHERE p.user_id = ? ORDER BY p.deadline IS NULL, p.deadline",
        (user["id"],),
    )
    return [dict(r) for r in rows]


@app.post("/api/projects")
def add_project(data: ProjectIn, user=Depends(current_user), db=Depends(get_db)):

    if data.client_id is not None:
        own_client(db, data.client_id, user)

    cur = db.execute(
        "INSERT INTO projects (user_id, client_id, title, description, deadline, budget, status, original_request) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            user["id"], data.client_id, data.title,
            data.description, data.deadline, data.budget,
            data.status, data.original_request
        )
    )

    return {"id": cur.lastrowid}


@app.get("/api/projects/{project_id}")
def get_project(project_id: int, user=Depends(current_user), db=Depends(get_db)):
    project = dict(own_project(db, project_id, user))
    project["brief"] = json.loads(project["brief"] or "null")
    project["tasks"] = [dict(r) for r in db.execute("SELECT * FROM tasks WHERE project_id = ? ORDER BY id", (project_id,))]
    project["payments"] = [
        payment_view(dict(r))
        for r in db.execute("SELECT * FROM payments WHERE project_id = ? ORDER BY due_date", (project_id,))
    ]
    return project


@app.put("/api/projects/{project_id}")
def update_project(project_id: int, data: ProjectIn,
                   user=Depends(current_user), db=Depends(get_db)):

    project = own_project(db, project_id, user)
    if data.client_id is not None:
      own_client(db, data.client_id, user)

    old_request = project["original_request"] or ""

    db.execute(
        "UPDATE projects SET client_id = ?, title = ?, description = ?, "
        "deadline = ?, budget = ?, status = ?, original_request = ? "
        "WHERE id = ?",
        (
            data.client_id,
            data.title,
            data.description,
            data.deadline,
            data.budget,
            data.status,
            data.original_request,
            project_id
        )
    )

    new_request = (data.original_request or "").strip()

    if new_request and (
        new_request != old_request or not project["brief"]
    ):
        brief = generate_basic_brief(new_request)
        db.execute(
            "UPDATE projects SET brief = ? WHERE id = ?",
            (json.dumps(brief), project_id)
        )
    else:
        brief = json.loads(project["brief"] or "null")

    return {"ok": True, "brief": brief}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: int, user=Depends(current_user), db=Depends(get_db)):
    db.execute("DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, user["id"]))
    return {"ok": True}


@app.put("/api/projects/{project_id}/brief")
def save_brief(project_id: int, data: BriefIn, user=Depends(current_user), db=Depends(get_db)):
    own_project(db, project_id, user)
    db.execute("UPDATE projects SET brief = ? WHERE id = ?", (json.dumps(data.model_dump()), project_id))
    return {"ok": True}


@app.post("/api/projects/{project_id}/analyse")
def analyse(project_id: int, user=Depends(current_user), db=Depends(get_db)):
    project = own_project(db, project_id, user)
    if not project["original_request"]:
        raise HTTPException(400, "Save the client request first")
    # Suggestions only. The freelancer reviews them and saves the brief.
    return ai.analyse_request(project["original_request"], project["title"])


@app.post("/api/projects/{project_id}/suggest-tasks")
def suggest_tasks(project_id: int, user=Depends(current_user), db=Depends(get_db)):
    project = own_project(db, project_id, user)
    brief = json.loads(project["brief"] or "null")
    if not brief or not brief.get("confirmed"):
        raise HTTPException(400, "Save at least one confirmed requirement first")
    tasks = ai.suggest_tasks(brief, project["title"])
    if tasks is None:
        return {
          "ai": False,
          "message": "AI is temporarily unavailable because the daily Gemini limit has been reached. Showing standard task suggestions instead.",
          "tasks": FALLBACK_TASKS
        }
    return {"ai": True, "tasks": tasks}


@app.get("/api/projects/{project_id}/feasibility")
def feasibility(project_id: int, user=Depends(current_user), db=Depends(get_db)):
    project = own_project(db, project_id, user)
    total = db.execute(
        "SELECT COALESCE(SUM(est_hours), 0) FROM tasks WHERE project_id = ? AND status != 'done'",
        (project_id,),
    ).fetchone()[0]
    if not project["deadline"]:
        return {"total_hours": total, "message": "Set a deadline to check whether the work fits."}

    end = date.fromisoformat(project["deadline"])
    working_days = 0
    day = date.today()
    while day <= end:
        if day.weekday() < user["work_days"]:
            working_days += 1
        day += timedelta(days=1)
    available = round(working_days * user["hours_per_day"], 1)

    if total <= available * 0.8:
        status, message = "ok", "Looks manageable."
    elif total <= available:
        status, message = "tight", "Fits, but there is little room for changes."
    else:
        status, message = "overloaded", "Not enough working hours before the deadline. Move the deadline or add capacity."
    return {
        "total_hours": total,
        "available_hours": available,
        "working_days": working_days,
        "status": status,
        "message": message,
    }


@app.get("/api/projects/{project_id}/payment-check")
def payment_check(project_id: int, user=Depends(current_user), db=Depends(get_db)):
    project = own_project(db, project_id, user)
    payments = [
        payment_view(dict(r))
        for r in db.execute("SELECT * FROM payments WHERE project_id = ?", (project_id,))
    ]
    issues = []
    if project["budget"] is None:
        issues.append("Project fee is missing.")
    if not payments:
        issues.append("No payment milestones entered.")
    for pay in payments:
        if not pay["due_date"]:
            issues.append(f"'{pay['label']}' has no due date.")
    if payments and project["budget"] is not None:
        total = sum(p["amount"] for p in payments)
        if abs(total - project["budget"]) > 0.01:
            issues.append(f"Milestones add up to {total:.2f}, but the fee is {project['budget']:.2f}.")
    return {"ok": not issues, "issues": issues}


# ---------- Tasks ----------

@app.post("/api/projects/{project_id}/tasks")
def add_task(project_id: int, data: TaskIn, user=Depends(current_user), db=Depends(get_db)):
    own_project(db, project_id, user)

    validate_parent_task(db, data.parent_id, project_id)

    cur = db.execute(
        "INSERT INTO tasks (project_id, parent_id, title, description, priority, status, "
        "start_date, due_date, est_hours) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (project_id, data.parent_id, data.title, data.description, data.priority, data.status,
         data.start_date, data.due_date, data.est_hours or 0),
    )
    return {"id": cur.lastrowid}


@app.put("/api/tasks/{task_id}")
def update_task(task_id: int, data: TaskIn, user=Depends(current_user), db=Depends(get_db)):
    existing_task = own_task(db, task_id, user)

    validate_parent_task(
        db,
        data.parent_id,
        existing_task["project_id"],
        task_id
    )

    db.execute(
        "UPDATE tasks SET parent_id = ?, title = ?, description = ?, priority = ?, status = ?, "
        "start_date = ?, due_date = ?, est_hours = ? WHERE id = ?",
        (data.parent_id, data.title, data.description, data.priority, data.status,
         data.start_date, data.due_date, data.est_hours or 0, task_id),
    )
    return {"ok": True}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, user=Depends(current_user), db=Depends(get_db)):
    own_task(db, task_id, user)
    db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    return {"ok": True}


# ---------- Payments ----------

@app.post("/api/projects/{project_id}/payments")
def add_payment(project_id: int, data: PaymentIn, user=Depends(current_user), db=Depends(get_db)):
    own_project(db, project_id, user)
    cur = db.execute(
        "INSERT INTO payments (project_id, label, amount, amount_paid, due_date) VALUES (?, ?, ?, ?, ?)",
        (project_id, data.label, data.amount, data.amount_paid or 0, data.due_date),
    )
    return {"id": cur.lastrowid}


@app.put("/api/payments/{payment_id}")
def update_payment(payment_id: int, data: PaymentIn, user=Depends(current_user), db=Depends(get_db)):
    own_payment(db, payment_id, user)
    db.execute(
        "UPDATE payments SET label = ?, amount = ?, amount_paid = ?, due_date = ? WHERE id = ?",
        (data.label, data.amount, data.amount_paid or 0, data.due_date, payment_id),
    )
    return {"ok": True}


@app.delete("/api/payments/{payment_id}")
def delete_payment(payment_id: int, user=Depends(current_user), db=Depends(get_db)):
    own_payment(db, payment_id, user)
    db.execute("DELETE FROM payments WHERE id = ?", (payment_id,))
    return {"ok": True}


# ---------- Dashboard ----------

@app.get("/api/dashboard")
def dashboard(user=Depends(current_user), db=Depends(get_db)):
    projects = [dict(r) for r in db.execute("SELECT * FROM projects WHERE user_id = ?", (user["id"],))]
    active = [p for p in projects if p["status"] == "active"]
    upcoming = sorted((p for p in active if p["deadline"]), key=lambda p: p["deadline"])[:5]

    payments = [
        payment_view(dict(r))
        for r in db.execute(
            "SELECT pay.* FROM payments pay JOIN projects pr ON pr.id = pay.project_id WHERE pr.user_id = ?",
            (user["id"],),
        )
    ]
    counts = Counter(
        r["status"] for r in db.execute(
            "SELECT t.status FROM tasks t JOIN projects p ON p.id = t.project_id WHERE p.user_id = ?",
            (user["id"],),
        )
    )
    task_status = {s: counts.get(s, 0) for s in ("todo", "doing", "done")}

    return {
        "active_projects": len(active),
        "completed_projects": len(projects) - len(active),
        "pending_tasks": task_status["todo"] + task_status["doing"],
        "outstanding": round(sum(p["outstanding"] for p in payments), 2),
        "overdue_count": sum(1 for p in payments if p["overdue"]),
        "upcoming_deadlines": upcoming,
        "task_status": task_status,
    }


# Serve the frontend. Keep this mount last so it doesn't catch the /api routes.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")