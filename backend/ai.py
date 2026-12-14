
"""Gemini AI integration for BriefReady."""

import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv


# Load API key from backend/.env
load_dotenv(Path(__file__).resolve().parent / ".env")

GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

GEMINI_URL = (
    f"https://generativelanguage.googleapis.com/v1beta/"
    f"models/{GEMINI_MODEL}:generateContent"
)

PRIORITIES = {"low", "medium", "high"}


# ---------- Gemini connection ----------

def ask_gemini(prompt: str) -> dict | None:

    if not GEMINI_KEY:
        print("GEMINI ERROR: API key is missing. Check backend/.env")
        return None

    try:
        response = httpx.post(
            GEMINI_URL,
            headers={
                "x-goog-api-key": GEMINI_KEY,
                "Content-Type": "application/json"
            },
            json={
                "contents": [
                    {
                        "parts": [
                            {"text": prompt}
                        ]
                    }
                ],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "temperature": 0.2
                }
            },
            timeout=httpx.Timeout(120.0, connect=20.0)
        )

        response.raise_for_status()

        data = response.json()

        candidates = data.get("candidates", [])

        if not candidates:
            print("GEMINI ERROR: No response candidates returned.")
            print(data.get("promptFeedback", data))
            return None

        parts = candidates[0].get("content", {}).get("parts", [])

        if not parts or "text" not in parts[0]:
            print("GEMINI ERROR: Response does not contain text.")
            return None

        result = json.loads(parts[0]["text"])

        if not isinstance(result, dict):
            print("GEMINI ERROR: Invalid JSON response format.")
            return None

        return result

    except httpx.HTTPStatusError as error:
        print("GEMINI HTTP ERROR:", error.response.status_code)
        print("DETAILS:", error.response.text[:1000])
        return None

    except httpx.RequestError as error:
        print("GEMINI CONNECTION ERROR:", str(error))
        return None

    except (ValueError, KeyError, IndexError, TypeError) as error:
        print("GEMINI RESPONSE ERROR:", str(error))
        return None


# ---------- Clean AI results ----------

def _clean_list(value) -> list[str]:

    if not isinstance(value, list):
        return []

    cleaned = []
    seen = set()

    for item in value:

        if not isinstance(item, str):
            continue

        item = item.strip()

        if not item:
            continue

        # Remove repeated points
        key = item.casefold()

        if key not in seen:
            seen.add(key)
            cleaned.append(item)

    return cleaned


# ---------- Analyse client requirements ----------

def analyse_request(request_text: str, title: str) -> dict:

    prompt = f"""
You are an experienced freelance project analyst.

Analyse the client's message and prepare a clear project requirements brief.

PROJECT TITLE:
{title}

CLIENT MESSAGE:
{request_text}

Return ONLY valid JSON with exactly these three keys:

{{
    "confirmed": [],
    "unclear": [],
    "questions": []
}}

RULES:

1. CONFIRMED:
- Include only requirements explicitly mentioned by the client.
- Keep each requirement clear and meaningful.
- Do not invent features or assumptions.
- Combine related requirements into one point.
- Do not repeat the same requirement.

2. UNCLEAR:
- Identify details that are genuinely missing or ambiguous.
- Consider the specific project and the client's message.
- Do not add generic points that are already answered.
- Do not repeat confirmed requirements.

3. QUESTIONS:
- Write useful questions that help clarify the unclear points.
- Each question must address a different missing detail.
- Do not ask questions whose answers are already in the message.
- Avoid unnecessary or repetitive questions.

IMPORTANT:
- Do not add generic website questions unless this is a website project.
- Do not assume the project is a website.
- Do not invent information.
- Keep the language professional and simple.
- Return empty arrays when there is nothing relevant to add.
"""

    result = ask_gemini(prompt)

    if result is None:
        return {
            "ai": False,
            "confirmed": [],
            "unclear": [],
            "questions": []
        }

    return {
        "ai": True,
        "confirmed": _clean_list(result.get("confirmed")),
        "unclear": _clean_list(result.get("unclear")),
        "questions": _clean_list(result.get("questions"))
    }


# ---------- Suggest project tasks ----------

def suggest_tasks(brief: dict, title: str) -> list[dict] | None:

    confirmed = _clean_list(brief.get("confirmed", []))

    if not confirmed:
        return None

    prompt = f"""
You are an experienced freelance project manager.

Create a practical task plan based on the confirmed requirements.

PROJECT:
{title}

CONFIRMED REQUIREMENTS:
{json.dumps(confirmed, ensure_ascii=False)}

Return ONLY valid JSON in this format:

{{
    "tasks": [
        {{
            "title": "Task title",
            "description": "What needs to be done",
            "priority": "high",
            "est_hours": 3
        }}
    ]
}}

RULES:
- Create tasks based on the actual requirements.
- Do not repeat tasks.
- Avoid unnecessary generic tasks.
- Break large requirements into manageable tasks.
- Use realistic hour estimates.
- Priority must be low, medium or high.
- Do not invent additional project features.
"""

    result = ask_gemini(prompt)

    if result is None:
        return None

    raw_tasks = result.get("tasks", [])

    if not isinstance(raw_tasks, list):
        return None

    tasks = []
    seen_titles = set()

    for item in raw_tasks:

        if not isinstance(item, dict):
            continue

        task_title = str(item.get("title", "")).strip()

        if not task_title:
            continue

        # Remove duplicate task titles
        title_key = task_title.casefold()

        if title_key in seen_titles:
            continue

        seen_titles.add(title_key)

        try:
            hours = float(item.get("est_hours", 0))
        except (TypeError, ValueError):
            hours = 0.0

        if hours < 0:
            hours = 0.0

        priority = str(item.get("priority", "medium")).lower()

        if priority not in PRIORITIES:
            priority = "medium"

        tasks.append({
            "title": task_title[:200],
            "description": str(item.get("description", "")).strip(),
            "priority": priority,
            "est_hours": hours
        })

    return tasks
