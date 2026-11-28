# Quizly — Online Quiz Portal

A small Flask and SQLite application for student quizzes and teacher score tracking.

## Run locally

Python 3.10+ is recommended.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m flask --app app run --host 127.0.0.1 --port 5001
```

Open <http://127.0.0.1:5001>. This address works only on the computer running the app; it is not a public deployment link. The SQLite database is created at `instance/quiz_portal.sqlite3` the first time the app starts.

## Deploy to PythonAnywhere

PythonAnywhere can run this Flask application with its SQLite database stored alongside the project files.

### 1. Push the project to GitHub

Create a GitHub repository, preferably private. From the project folder in the VS Code terminal, run the following and replace the remote URL with your repository's URL:

```powershell
git init
git add .gitignore README.md app.py requirements.txt static templates
git commit -m "Prepare Quizly for deployment"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

The `.gitignore` excludes `.venv`, `__pycache__`, and `instance`, so your local database is not uploaded.

### 2. Clone it on PythonAnywhere

Create a PythonAnywhere account. In **Consoles**, open a **Bash** console and run the following, replacing the GitHub URL. Choose a Python version available in PythonAnywhere and use that same version when you create the web app:

```bash
git clone https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git ~/quizly
cd ~/quizly
mkvirtualenv --python=/usr/bin/python3.13 quizly
pip install -r requirements.txt
```

If you selected a different Python version, replace `/usr/bin/python3.13` with its interpreter path.

### 3. Configure the web app

In PythonAnywhere's **Web** tab, choose **Add a new web app** → **Manual configuration** and select the same Python version used for the virtual environment. Set the virtualenv to:

```text
/home/YOUR-PA-USERNAME/.virtualenvs/quizly
```

Open the WSGI configuration file linked from the Web tab. Replace its application section with the following, filling in your PythonAnywhere username and unique passwords:

```python
import os
import sys

project_path = "/home/YOUR-PA-USERNAME/quizly"
sys.path.insert(0, project_path)

# Keep these secrets in the WSGI file, not in GitHub or app.py.
os.environ["SECRET_KEY"] = "PASTE-A-LONG-RANDOM-SECRET-HERE"
os.environ["QUIZLY_SHOW_DEMO_CREDENTIALS"] = "false"
os.environ["QUIZLY_TEACHER_PASSWORD"] = "SET-A-UNIQUE-TEACHER-PASSWORD"
os.environ["QUIZLY_PURVI_PASSWORD"] = "SET-A-UNIQUE-PURVI-PASSWORD"
os.environ["QUIZLY_PRIYANKA_PASSWORD"] = "SET-A-UNIQUE-PRIYANKA-PASSWORD"

from app import app as application
```

Generate a secret locally with `python -c "import secrets; print(secrets.token_hex(32))"`. Keep the WSGI file and passwords private. These account passwords are used when the hosted database is first created; changing the environment values later does not reset existing account passwords.

Click **Reload** in the Web tab, then visit `https://YOUR-PA-USERNAME.pythonanywhere.com`. To publish later code changes, run `cd ~/quizly && git pull` in the Bash console, then click **Reload** again.

## Demo accounts

These credentials are for local testing only. Configure unique passwords in the PythonAnywhere WSGI file before deployment.

| Role | Username | Password |
|---|---|---|
| Student (Purvi) | `purvi` | `purvi123` |
| Student (Priyanka) | `priyanka` | `Student@123` |
| Teacher (Priya) | `priya` | `Teacher@123` |

Login passwords are stored as hashes. Three consecutive failed logins lock a username for 15 minutes. A successful login clears its failed-attempt record.

## Included behavior

- Role-protected student and teacher dashboards.
- One attempt per student per quiz, enforced in SQLite.
- At least one answer is required to submit; unanswered questions receive zero.
- Scoring: +4 for correct, −1 for incorrect, with a minimum score of zero.
- Grades use the final score as a percentage of total marks: A (80%+), B (60–79%), C (40–59%), and Fail (below 40%).
- CSRF tokens protect all form submissions.

Set a strong `SECRET_KEY` environment variable before hosting the app beyond local development. For example, in PowerShell:

```powershell
$env:SECRET_KEY = "replace-with-a-long-random-secret"
python app.py
```
