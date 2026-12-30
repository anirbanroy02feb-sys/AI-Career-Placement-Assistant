
import os
from io import BytesIO
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request,
    redirect, url_for, session, flash
)

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
from google import genai
from pypdf import PdfReader


# =====================================
# CONFIGURATION
# =====================================

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.getenv(
    "SECRET_KEY", "career-ai-secret-key"
)

app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///career_ai.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

db = SQLAlchemy(app)


# =====================================
# GEMINI AI
# =====================================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

client = None

if GEMINI_API_KEY:
    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        print("Gemini initialized successfully.")
    except Exception as e:
        print("Gemini initialization error:", repr(e))


def ask_gemini(prompt):

    if not client:
        return "Gemini API key missing. Please check your .env file."

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt
        )

        return response.text or "AI returned an empty response."

    except Exception as e:
        print("GEMINI ERROR:", repr(e))
        return "AI response failed. Check API key, internet and model access."


# =====================================
# DATABASE MODELS
# =====================================

class User(db.Model):

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)


class Analysis(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    resume_text = db.Column(db.Text)
    result = db.Column(db.Text)

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )


with app.app_context():
    db.create_all()


# =====================================
# LOGIN REQUIRED
# =====================================

def login_required(func):

    @wraps(func)
    def wrapper(*args, **kwargs):

        if "user_id" not in session:
            flash("Please login first.")
            return redirect(url_for("login"))

        return func(*args, **kwargs)

    return wrapper


# =====================================
# HOME
# =====================================

@app.route("/")
def home():

    if "user_id" in session:
        return redirect(url_for("dashboard"))

    return render_template("index.html")


# =====================================
# REGISTER
# =====================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("All fields are required.")
            return redirect(url_for("register"))

        if len(password) < 6:
            flash("Password must contain at least 6 characters.")
            return redirect(url_for("register"))

        if User.query.filter_by(email=email).first():
            flash("Email already registered.")
            return redirect(url_for("register"))

        user = User(
            name=name,
            email=email,
            password=generate_password_hash(password)
        )

        try:
            db.session.add(user)
            db.session.commit()

            flash("Registration successful. Please login.")
            return redirect(url_for("login"))

        except Exception as e:
            db.session.rollback()
            print("REGISTER ERROR:", repr(e))
            flash("Registration failed.")

    return render_template("register.html")


# =====================================
# LOGIN
# =====================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password, password):

            session.clear()
            session["user_id"] = user.id
            session["user_name"] = user.name

            flash("Login successful!")
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.")

    return render_template("login.html")


# =====================================
# DASHBOARD
# =====================================

@app.route("/dashboard")
@login_required
def dashboard():

    analyses = Analysis.query.filter_by(
        user_id=session["user_id"]
    ).order_by(
        Analysis.created_at.desc()
    ).all()

    return render_template(
        "dashboard.html",
        name=session.get("user_name"),
        analyses=analyses
    )


# =====================================
# CAREER GUIDANCE
# =====================================

@app.route("/career-guidance", methods=["GET", "POST"])
@app.route("/career_guidance", methods=["GET", "POST"])
@login_required
def career_guidance():

    result = None

    if request.method == "POST":

        skills = request.form.get("skills", "").strip()
        education = request.form.get("education", "").strip()
        interests = request.form.get("interests", "").strip()
        goal = request.form.get("goal", "").strip()

        if not any([skills, education, interests, goal]):
            flash("Please enter your career details.")
            return redirect(url_for("career_guidance"))

        prompt = f"""
You are a professional AI Career Guidance Assistant.

Education: {education}
Skills: {skills}
Interests: {interests}
Career Goal: {goal}

Prepare a practical career guidance report.

Include:
1. Suitable career options
2. Skills to learn
3. Step-by-step learning roadmap
4. Beginner-friendly project ideas
5. Internship guidance
6. Interview preparation
7. Career improvement tips

Use simple English and clear headings.
"""

        result = ask_gemini(prompt)

    return render_template("career.html", result=result)


# =====================================
# RESUME ANALYZER - PDF UPLOAD
# =====================================

@app.route("/resume-analyzer", methods=["GET", "POST"])
@app.route("/resume_analyzer", methods=["GET", "POST"])
@login_required
def resume_analyzer():

    result = None

    if request.method == "POST":

        uploaded_file = request.files.get("resume")

        if not uploaded_file or not uploaded_file.filename:
            flash("Please select your resume PDF.")
            return redirect(url_for("resume_analyzer"))

        if not uploaded_file.filename.lower().endswith(".pdf"):
            flash("Only PDF files are supported.")
            return redirect(url_for("resume_analyzer"))

        try:

            pdf_data = uploaded_file.read()

            if len(pdf_data) > 5 * 1024 * 1024:
                flash("PDF must be smaller than 5 MB.")
                return redirect(url_for("resume_analyzer"))

            reader = PdfReader(BytesIO(pdf_data))

            if reader.is_encrypted:
                flash("Please upload an unlocked PDF.")
                return redirect(url_for("resume_analyzer"))

            resume_text = "\n".join(
                page.extract_text() or ""
                for page in reader.pages
            )

            if not resume_text.strip():
                flash("No readable text found. Please upload a text-based PDF.")
                return redirect(url_for("resume_analyzer"))

            prompt = f"""
You are an expert AI Resume Analyzer.

Analyze the following student's resume:

{resume_text[:30000]}

Prepare a detailed report with:

1. Overall Resume Feedback
2. Skills Identified
3. Strengths
4. Missing Skills
5. ATS Improvement Suggestions
6. Suitable Entry-Level Job Roles
7. Project Recommendations
8. Interview Preparation Suggestions
9. Resume Improvement Tips

Give honest, practical and beginner-friendly feedback.
Use simple English and clear headings.
"""

            result = ask_gemini(prompt)

            analysis = Analysis(
                user_id=session["user_id"],
                resume_text=resume_text,
                result=result
            )

            db.session.add(analysis)
            db.session.commit()

        except Exception as e:

            db.session.rollback()

            print("RESUME ANALYZER ERROR:", repr(e))

            flash("Resume analysis failed. Check the terminal for details.")

    return render_template(
        "resume_analyzer.html",
        result=result
    )


# =====================================
# RESUME HISTORY
# =====================================

@app.route("/resume-history")
@login_required
def resume_history():

    analyses = Analysis.query.filter_by(
        user_id=session["user_id"]
    ).order_by(
        Analysis.created_at.desc()
    ).all()

    return render_template(
        "dashboard.html",
        name=session.get("user_name"),
        analyses=analyses
    )


# =====================================
# GEMINI CONNECTION TEST
# =====================================

@app.route("/test-ai")
@login_required
def test_ai():

    result = ask_gemini(
        "Introduce yourself as an AI Career and Placement Assistant."
    )

    return f"<h2>Gemini AI Test</h2><pre>{result}</pre>"


# =====================================
# LOGOUT
# =====================================

@app.route("/logout")
def logout():

    session.clear()
    flash("You have been logged out.")

    return redirect(url_for("home"))


# =====================================
# ERROR HANDLERS
# =====================================

@app.errorhandler(404)
def page_not_found(error):
    return "<h2>404 - Page Not Found</h2>", 404


@app.errorhandler(413)
def file_too_large(error):
    return "<h2>File too large. Maximum size is 5 MB.</h2>", 413


@app.errorhandler(500)
def internal_error(error):

    db.session.rollback()

    return "<h2>500 - Internal Server Error</h2>", 500


# =====================================
# RUN APPLICATION
# =====================================

if __name__ == "__main__":

    print("====================================")
    print("AI CAREER & PLACEMENT ASSISTANT")
    print("====================================")

    print("Gemini API:", "Loaded" if client else "Missing")
    print("Server: http://127.0.0.1:5000")

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )
