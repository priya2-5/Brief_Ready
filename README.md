# BriefReady

## What BriefReady Does

BriefReady is a project management application designed to help freelancers organize client requests, understand project requirements, and manage projects.

It analyses client requests and separates confirmed requirements, unclear requirements, and questions that need clarification.

## How to Run It

1. Install Python.
2. Open the BriefReady project folder in a terminal.
3. Create a virtual environment:

   ```bash
   python -m venv venv
   ```

4. Activate the virtual environment.

   **Windows:**
   ```bash
   venv\Scripts\activate
   ```

   **Mac/Linux:**
   ```bash
   source venv/bin/activate
   ```

5. Install the required packages:

   ```bash
   pip install -r requirements.txt
   ```

6. Create a file named `.env` inside the `backend` folder and add:

   ```env
   GEMINI_API_KEY=your_key_here
   ```

   Replace the placeholder with your actual Gemini API key. Never commit the `.env` file. If an `.env.example` file is provided, it must contain placeholder values only.

7. Open the backend folder:

   ```bash
   cd backend
   ```

8. Start the application:

   ```bash
   python -m uvicorn main:app --reload
   ```

9. Open the application in your browser:

   `http://127.0.0.1:8000`

**Project structure:** The `frontend` and `backend` folders should be inside the main BriefReady folder, alongside `requirements.txt`.

## What Works Now

- User registration and login.
- Creating and editing project details.
- Saving original client requests.
- Built-in Python rule-based requirements analysis.
- Identifying confirmed requirements.
- Identifying vague or unclear requirements.
- Generating questions for missing or unclear information.

Optional Gemini-based analysis is included for selected AI-powered features, subject to API configuration and availability.

## Limitations

- Name detection uses simple pattern matching and may not identify every name or introduction correctly.
- The phrase `this is [name]` may remove ordinary words. For example, `this is my site` may be processed incorrectly.
- Budget detection may interpret a nearby number as the budget amount even when it refers to something else, such as the number of website pages.
- Saving project details may regenerate the requirements brief and overwrite manually edited content if automatic regeneration has not been disabled.
- Gemini API usage has daily limits. AI-powered features may become temporarily unavailable after the limit is reached.
- Login tokens do not expire and are stored in the local database. This is a demo-level implementation and is not intended as a production authentication system.
- Profile saving, task completion, and dashboard counts have not yet been confirmed through testing.

## Future Work

- Improve greeting and name detection.
- Improve budget amount recognition.
- Add an explicit button to regenerate the requirements brief.
- Preserve manually edited briefs when project details are saved.
- Improve profile, task, and dashboard functionality.

## Team and Contributions

**Team members:** Shanmuga Priya S and Sorna Lakshmi S.

**My contribution:** Worked on the BriefReady application, including registration and login, project and client-related pages, saving client requests, and Python rule-based requirements analysis.

**Teammate's contribution:** Worked on the BriefReady application, including registration and login, project and client-related pages, saving client requests, and Python rule-based requirements analysis.


## AI Use

BriefReady includes optional Gemini API integration for selected AI-powered features.

The built-in Python rule-based requirements analysis works independently of Gemini, so basic request analysis does not require an AI API call.
