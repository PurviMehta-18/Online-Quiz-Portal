import hmac
import json
import math
import os
import secrets
import sqlite3
import time
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


DATABASE = Path(__file__).parent / "instance" / "quiz_portal.sqlite3"
LOCKOUT_SECONDS = 15 * 60
OPTIONS = ("A", "B", "C", "D")

DEMO_QUIZZES = (
    {
        "title": "Python Fundamentals",
        "description": "Review the building blocks of Python.",
        "questions": (
            ("Which keyword defines a function in Python?", ("func", "def", "function", "lambda"), "B"),
            ("What is the result of len('quiz')?", ("3", "4", "5", "Error"), "B"),
            ("Which type stores an ordered, changeable collection?", ("Tuple", "Set", "List", "Frozen set"), "C"),
            ("How do you start a single-line comment?", ("//", "#", "--", "/*"), "B"),
            ("Which value represents the absence of a value?", ("None", "null", "undefined", "0"), "A"),
        ),
    },
    {
        "title": "Web Development Basics",
        "description": "A quick check on HTTP and the web.",
        "questions": (
            ("What does HTML stand for?", ("Hyper Trainer Marking Language", "HyperText Markup Language", "HighText Machine Language", "Home Tool Markup Language"), "B"),
            ("Which HTTP method is commonly used to retrieve a page?", ("POST", "PUT", "GET", "PATCH"), "C"),
            ("Which language is primarily used to style web pages?", ("CSS", "SQL", "Bash", "XML"), "A"),
            ("What does URL stand for?", ("Uniform Resource Locator", "Universal Reference Link", "Unified Routing Language", "User Resource List"), "A"),
        ),
    },
)


def create_app(test_config=None):
    """Create and configure the quiz portal application."""
    app = Flask(__name__, instance_path=str(DATABASE.parent), instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "local-development-key-change-me"),
        DATABASE=str(DATABASE),
        SHOW_DEMO_CREDENTIALS=os.environ.get("QUIZLY_SHOW_DEMO_CREDENTIALS", "true").lower()
        in {"1", "true", "yes"},
        INITIAL_TEACHER_PASSWORD=os.environ.get("QUIZLY_TEACHER_PASSWORD", "Teacher@123"),
        INITIAL_PURVI_PASSWORD=os.environ.get("QUIZLY_PURVI_PASSWORD", "purvi123"),
        INITIAL_PRIYANKA_PASSWORD=os.environ.get("QUIZLY_PRIYANKA_PASSWORD", "Student@123"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    initialize_database(app)

    @app.before_request
    def ensure_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)

    @app.route("/")
    def index():
        if "user_id" not in session:
            return redirect(url_for("login"))
        endpoint = "teacher_dashboard" if session.get("role") == "teacher" else "student_dashboard"
        return redirect(url_for(endpoint))

    @app.route("/login", methods=("GET", "POST"))
    def login():
        if session.get("user_id"):
            return redirect(url_for("index"))

        if request.method == "POST":
            validate_csrf_token()
            username = request.form.get("username", "").strip().lower()
            password = request.form.get("password", "")
            if not username or not password:
                flash("Enter both your username and password.", "error")
                return render_template("login.html")

            db = get_db()
            now = time.time()
            lockout = db.execute(
                "SELECT attempts, locked_until FROM login_attempts WHERE username = ?",
                (username,),
            ).fetchone()
            if lockout and lockout["locked_until"] and lockout["locked_until"] > now:
                minutes = max(1, math.ceil((lockout["locked_until"] - now) / 60))
                flash(f"This account is temporarily locked. Try again in about {minutes} minute(s).", "error")
                return render_template("login.html"), 429

            user = db.execute(
                "SELECT id, username, display_name, password_hash, role FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            if user and check_password_hash(user["password_hash"], password):
                db.execute("DELETE FROM login_attempts WHERE username = ?", (username,))
                db.commit()
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["display_name"] = user["display_name"]
                session["role"] = user["role"]
                session["csrf_token"] = secrets.token_urlsafe(32)
                flash(f"Welcome back, {user['display_name']}!", "success")
                return redirect(url_for("index"))

            attempts = lockout["attempts"] if lockout and lockout["locked_until"] is None else 0
            attempts += 1
            locked_until = now + LOCKOUT_SECONDS if attempts >= 3 else None
            db.execute(
                """INSERT INTO login_attempts (username, attempts, locked_until)
                   VALUES (?, ?, ?)
                   ON CONFLICT(username) DO UPDATE SET attempts = excluded.attempts,
                       locked_until = excluded.locked_until""",
                (username, attempts, locked_until),
            )
            db.commit()
            if locked_until:
                flash("Too many failed attempts. This account is locked for 15 minutes.", "error")
                return render_template("login.html"), 429
            flash(f"Incorrect username or password. {3 - attempts} attempt(s) remaining.", "error")

        return render_template("login.html")

    @app.route("/logout", methods=("POST",))
    @login_required
    def logout():
        validate_csrf_token()
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("login"))

    @app.route("/student")
    @role_required("student")
    def student_dashboard():
        db = get_db()
        quizzes = db.execute(
            """SELECT q.id, q.title, q.description, COUNT(questions.id) AS question_count,
                      attempts.id AS attempt_id
               FROM quizzes AS q
               LEFT JOIN questions ON questions.quiz_id = q.id
               LEFT JOIN attempts ON attempts.quiz_id = q.id AND attempts.student_id = ?
               GROUP BY q.id ORDER BY q.id""",
            (session["user_id"],),
        ).fetchall()
        attempts = db.execute(
            """SELECT attempts.id, attempts.score, attempts.total_marks, attempts.grade,
                      attempts.completed_at, quizzes.title
               FROM attempts JOIN quizzes ON quizzes.id = attempts.quiz_id
               WHERE attempts.student_id = ? ORDER BY attempts.completed_at DESC""",
            (session["user_id"],),
        ).fetchall()
        return render_template("student_dashboard.html", quizzes=quizzes, attempts=attempts)

    @app.route("/quiz/<int:quiz_id>")
    @role_required("student")
    def take_quiz(quiz_id):
        db = get_db()
        quiz = db.execute("SELECT id, title, description FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if not quiz:
            abort(404)
        if has_attempted(db, quiz_id, session["user_id"]):
            flash("You have already attempted this quiz.", "info")
            return redirect(url_for("student_dashboard"))
        questions = db.execute(
            """SELECT id, prompt, option_a, option_b, option_c, option_d
               FROM questions WHERE quiz_id = ? ORDER BY id""",
            (quiz_id,),
        ).fetchall()
        return render_template("take_quiz.html", quiz=quiz, questions=questions)

    @app.route("/quiz/<int:quiz_id>/submit", methods=("POST",))
    @role_required("student")
    def submit_quiz(quiz_id):
        validate_csrf_token()
        db = get_db()
        quiz = db.execute("SELECT id, title FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if not quiz:
            abort(404)

        questions = db.execute(
            "SELECT id, correct_option FROM questions WHERE quiz_id = ? ORDER BY id",
            (quiz_id,),
        ).fetchall()
        answers = {}
        correct_count = 0
        wrong_count = 0
        for question in questions:
            selected = request.form.get(f"question_{question['id']}", "")
            if selected and selected not in OPTIONS:
                flash("An answer was invalid. Please check your selections and submit again.", "error")
                return redirect(url_for("take_quiz", quiz_id=quiz_id))
            if selected:
                is_correct = selected == question["correct_option"]
                correct_count += int(is_correct)
                wrong_count += int(not is_correct)
                answers[str(question["id"])] = {
                    "selected": selected,
                    "correct": question["correct_option"],
                }
            else:
                answers[str(question["id"])] = {
                    "selected": None,
                    "correct": question["correct_option"],
                }

        if not any(answer["selected"] for answer in answers.values()):
            flash("Answer at least one question before submitting.", "error")
            return redirect(url_for("take_quiz", quiz_id=quiz_id))

        total_marks = len(questions) * 4
        score = max(0, correct_count * 4 - wrong_count)
        percentage = score / total_marks * 100 if total_marks else 0
        grade = "A" if percentage >= 80 else "B" if percentage >= 60 else "C" if percentage >= 40 else "Fail"

        db.execute("BEGIN IMMEDIATE")
        try:
            if has_attempted(db, quiz_id, session["user_id"]):
                db.rollback()
                flash("This quiz has already been submitted from your account.", "info")
                return redirect(url_for("student_dashboard"))
            cursor = db.execute(
                """INSERT INTO attempts
                   (student_id, quiz_id, score, total_marks, grade, answers, completed_at)
                   VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
                (session["user_id"], quiz_id, score, total_marks, grade, json.dumps(answers)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("This quiz has already been submitted from your account.", "info")
            return redirect(url_for("student_dashboard"))

        return redirect(url_for("view_result", attempt_id=cursor.lastrowid))

    @app.route("/attempt/<int:attempt_id>")
    @login_required
    def view_result(attempt_id):
        db = get_db()
        attempt = db.execute(
            """SELECT attempts.*, quizzes.title
               FROM attempts JOIN quizzes ON quizzes.id = attempts.quiz_id
               WHERE attempts.id = ? AND attempts.student_id = ?""",
            (attempt_id, session["user_id"]),
        ).fetchone()
        if session.get("role") != "student" or not attempt:
            abort(404)
        answers = json.loads(attempt["answers"])
        questions = db.execute(
            """SELECT id, prompt, option_a, option_b, option_c, option_d
               FROM questions WHERE quiz_id = ? ORDER BY id""",
            (attempt["quiz_id"],),
        ).fetchall()
        return render_template("result.html", attempt=attempt, answers=answers, questions=questions)

    @app.route("/teacher")
    @role_required("teacher")
    def teacher_dashboard():
        rows = get_db().execute(
            """SELECT users.display_name, users.username, quizzes.title,
                      attempts.score, attempts.total_marks, attempts.grade,
                      attempts.completed_at
               FROM users CROSS JOIN quizzes
               LEFT JOIN attempts ON attempts.student_id = users.id
                   AND attempts.quiz_id = quizzes.id
               WHERE users.role = 'student'
               ORDER BY users.display_name, quizzes.title"""
        ).fetchall()
        students = get_db().execute(
            "SELECT COUNT(*) AS count FROM users WHERE role = 'student'"
        ).fetchone()["count"]
        quizzes = get_db().execute("SELECT COUNT(*) AS count FROM quizzes").fetchone()["count"]
        completed = get_db().execute("SELECT COUNT(*) AS count FROM attempts").fetchone()["count"]
        return render_template(
            "teacher_dashboard.html",
            rows=rows,
            student_count=students,
            quiz_count=quizzes,
            completed_count=completed,
        )

    @app.teardown_appcontext
    def close_database(_error=None):
        db = g.pop("database", None)
        if db is not None:
            db.close()

    return app


def get_db():
    """Return this request's SQLite connection."""
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE"])
        g.database.row_factory = sqlite3.Row
        g.database.execute("PRAGMA foreign_keys = ON")
    return g.database


def initialize_database(app):
    """Create database tables and add demo users/quizzes on first run."""
    with sqlite3.connect(app.config["DATABASE"]) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('student', 'teacher'))
            );
            CREATE TABLE IF NOT EXISTS login_attempts (
                username TEXT PRIMARY KEY,
                attempts INTEGER NOT NULL DEFAULT 0,
                locked_until REAL
            );
            CREATE TABLE IF NOT EXISTS quizzes (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY,
                quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
                prompt TEXT NOT NULL,
                option_a TEXT NOT NULL,
                option_b TEXT NOT NULL,
                option_c TEXT NOT NULL,
                option_d TEXT NOT NULL,
                correct_option TEXT NOT NULL CHECK (correct_option IN ('A', 'B', 'C', 'D'))
            );
            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY,
                student_id INTEGER NOT NULL REFERENCES users(id),
                quiz_id INTEGER NOT NULL REFERENCES quizzes(id),
                score INTEGER NOT NULL,
                total_marks INTEGER NOT NULL,
                grade TEXT NOT NULL,
                answers TEXT NOT NULL,
                completed_at TEXT NOT NULL,
                UNIQUE (student_id, quiz_id)
            );
            """
        )

        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            db.executemany(
                """INSERT INTO users (username, display_name, password_hash, role)
                   VALUES (?, ?, ?, ?)""",
                (
                    ("priya", "Priya", generate_password_hash(app.config["INITIAL_TEACHER_PASSWORD"]), "teacher"),
                    ("purvi", "Purvi", generate_password_hash(app.config["INITIAL_PURVI_PASSWORD"]), "student"),
                ),
            )

        db.execute(
            """DELETE FROM attempts
               WHERE student_id IN (SELECT id FROM users WHERE username = 'sam')"""
        )
        db.execute("DELETE FROM users WHERE username = 'sam'")
        db.execute("DELETE FROM login_attempts WHERE username = 'sam'")
        db.execute(
            """UPDATE users SET username = 'priya', display_name = 'Priya'
               WHERE username = 'teacher' AND role = 'teacher'"""
        )
        db.execute(
            "UPDATE users SET display_name = 'Priya' WHERE username = 'priya' AND role = 'teacher'"
        )
        db.execute("DELETE FROM login_attempts WHERE username IN ('alice', 'purvi', 'teacher', 'priya')")
        db.execute(
            """UPDATE users SET username = 'purvi', display_name = 'Purvi', password_hash = ?
               WHERE username = 'alice' AND role = 'student'""",
            (generate_password_hash(app.config["INITIAL_PURVI_PASSWORD"]),),
        )
        db.execute(
            """INSERT INTO users (username, display_name, password_hash, role)
               SELECT 'priyanka', 'Priyanka', ?, 'student'
               WHERE NOT EXISTS (SELECT 1 FROM users WHERE username = 'priyanka')""",
            (generate_password_hash(app.config["INITIAL_PRIYANKA_PASSWORD"]),),
        )

        if db.execute("SELECT COUNT(*) FROM quizzes").fetchone()[0] == 0:
            for quiz in DEMO_QUIZZES:
                cursor = db.execute(
                    "INSERT INTO quizzes (title, description) VALUES (?, ?)",
                    (quiz["title"], quiz["description"]),
                )
                db.executemany(
                    """INSERT INTO questions
                       (quiz_id, prompt, option_a, option_b, option_c, option_d, correct_option)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        (cursor.lastrowid, prompt, *options, correct)
                        for prompt, options, correct in quiz["questions"]
                    ),
                )


def has_attempted(db, quiz_id, student_id):
    return db.execute(
        "SELECT 1 FROM attempts WHERE quiz_id = ? AND student_id = ?",
        (quiz_id, student_id),
    ).fetchone() is not None


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login"))
        return view(**kwargs)

    return wrapped_view


def role_required(role):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped_view(**kwargs):
            if session.get("role") != role:
                abort(403)
            return view(**kwargs)

        return wrapped_view

    return decorator


def validate_csrf_token():
    submitted = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if not expected or not hmac.compare_digest(submitted, expected):
        abort(400, description="The form expired or could not be verified. Please try again.")


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
