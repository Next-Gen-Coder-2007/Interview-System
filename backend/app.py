from flask import Flask, render_template, redirect, url_for, request, flash, session, send_from_directory, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import base64
from sqlalchemy import func
import io
from PIL import Image
from datetime import datetime, timedelta
import os
import random
import string
import json
import google.generativeai as genai
import pdfplumber


def compress_and_convert_to_base64(image):
    img = Image.open(image)
    img.thumbnail((200, 200))
    img_byte_arr = io.BytesIO()
    img.save(img_byte_arr, format='PNG')
    img_byte_arr = img_byte_arr.getvalue()
    img_base64 = base64.b64encode(img_byte_arr).decode('utf-8')
    return img_base64

app = Flask(__name__, template_folder="../frontend")
app.config['SECRET_KEY'] = '123456789'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///../database/db.sqlite3'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(os.getcwd(), 'uploads')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db = SQLAlchemy(app)
GEMINI_API_KEY = ""
genai.configure(api_key=GEMINI_API_KEY)
QUESTION_MODEL = "models/gemini-1.5-flash"
EVALUATION_MODEL = "models/gemini-1.5-flash"

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    profile_picture = db.Column(db.Text, nullable=True)
    interviews = db.relationship('Interview', back_populates='user', cascade="all, delete-orphan")

class Interview(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(100))
    domain = db.Column(db.String(100))
    status = db.Column(db.String(100))
    description = db.Column(db.Text)
    duration = db.Column(db.Text)
    resume_text = db.Column(db.Text, nullable=True) 
    skills = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship('User', back_populates='interviews')
    attempts = db.relationship('Attempt', back_populates='interview', cascade="all, delete-orphan")

class Attempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    interview_id = db.Column(db.Integer, db.ForeignKey('interview.id'), nullable=False)
    attempt_number = db.Column(db.Integer, nullable=False, default=1)
    attempted_at = db.Column(db.DateTime, default=datetime.utcnow)
    total_score = db.Column(db.Float, nullable=True)
    interview = db.relationship('Interview', back_populates='attempts')
    questions_answers = db.relationship('QuestionAnswer', back_populates='attempt', cascade="all, delete-orphan")


class QuestionAnswer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey('attempt.id'), nullable=False)
    question = db.Column(db.Text, nullable=False)
    answer = db.Column(db.Text, nullable=False)
    feedback = db.Column(db.Text, nullable=True)
    score = db.Column(db.Float, nullable=True)
    attempt = db.relationship('Attempt', back_populates='questions_answers')


def extract_text_from_pdf(file_path):
    text = ""
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            text += page.extract_text() or ""
    return text


def extract_skills_from_text(text):
    text_lower = text.lower()
    found = [skill for skill in SKILL_KEYWORDS if skill in text_lower]
    return list(set(found))
def extract_skills_with_gemini(text):
    prompt = f"""
    You are an expert in resume analysis.
    Extract all relevant skills from the following resume text.
    Return only a comma-separated list of skills, no extra text or formatting.
    Resume text:
    {text}
    """
    model_instance = genai.GenerativeModel(model_name=QUESTION_MODEL)
    response = model_instance.generate_content(prompt)
    return response.text

@app.template_filter('format_time')
def format_time(timestamp):
    dt = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ")
    return dt.strftime("%I:%M %p")

@app.before_request
def create_tables():
    db.create_all()

@app.route('/')
def home():
    return render_template("home.html")

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        confirm_password = request.form['confirm_password']

        if password != confirm_password:
            flash('Passwords do not match!', 'danger')
            return redirect(url_for('register'))

        if User.query.filter_by(email=email).first():
            flash('Email already exists!', 'danger')
            return redirect(url_for('register'))

        hashed_password = generate_password_hash(password)
        new_user = User(username=username, email=email, password=hashed_password)
        db.session.add(new_user)
        db.session.commit()

        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password, password):
            session['user_id'] = user.id
            flash('Login successful!', 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password.', 'danger')

    return render_template('login.html')
from datetime import datetime, timedelta

@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect(url_for('login'))

    user_id = session['user_id']
    user = User.query.get(user_id)

    now = datetime.utcnow()
    last_month = now - timedelta(days=30)

    # Filter interviews by user
    total_interviews = Interview.query.filter_by(user_id=user_id).count()
    completed_interviews = Interview.query.filter_by(user_id=user_id, status='Completed').count()
    pending_interviews = Interview.query.filter_by(user_id=user_id, status='Pending').count()

    total_last_month = Interview.query.filter(
        Interview.user_id == user_id,
        Interview.created_at >= last_month,
        Interview.created_at <= now
    ).count()

    completed_last_month = Interview.query.filter(
        Interview.user_id == user_id,
        Interview.created_at >= last_month,
        Interview.created_at <= now,
        Interview.status == 'Completed'
    ).count()

    pending_last_month = Interview.query.filter(
        Interview.user_id == user_id,
        Interview.created_at >= last_month,
        Interview.created_at <= now,
        Interview.status == 'Pending'
    ).count()

    def calculate_change(current, previous):
        if previous == 0:
            return 0
        return round(((current - previous) / previous) * 100, 0)

    total_change = calculate_change(total_interviews, total_last_month)
    completed_change = calculate_change(completed_interviews, completed_last_month)
    pending_change = calculate_change(pending_interviews, pending_last_month)

    recent_interviews = Interview.query.filter_by(user_id=user_id).order_by(
        Interview.created_at.desc()
    ).limit(5).all()

    return render_template(
        'dashboard/dashboard_main.html',
        total_interviews=total_interviews,
        completed_interviews=completed_interviews,
        pending_interviews=pending_interviews,
        total_change=total_change,
        completed_change=completed_change,
        pending_change=pending_change,
        recent_interviews=recent_interviews,
        date_today=datetime.now().strftime('%b %d, %Y'),
        user=user
    )

@app.route('/logout')
def logout():
    session.pop('user_id', None)
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user = User.query.get(session['user_id'])

    if request.method == 'POST':
        if 'profilePicture' in request.files:
            file = request.files['profilePicture']
            if file and file.filename != '':
                try:
                    img_base64 = compress_and_convert_to_base64(file.stream)
                    user.profile_picture = img_base64
                    db.session.commit()
                    flash('Profile picture updated successfully!', 'success')
                except Exception as e:
                    flash('An error occurred while updating the profile picture.', 'error')

        if 'name' in request.form:
            name = request.form['name']
            if name != user.username:
                user.username = name
                db.session.commit()
                flash('Name updated successfully!', 'success')

        if 'currentPassword' in request.form and 'newPassword' in request.form and 'confirmPassword' in request.form:
            current_password = request.form['currentPassword']
            new_password = request.form['newPassword']
            confirm_password = request.form['confirmPassword']

            if check_password_hash(user.password, current_password):
                if new_password == confirm_password:
                    user.password = generate_password_hash(new_password)
                    db.session.commit()
                    flash('Password updated successfully!', 'success')
                else:
                    flash('New passwords do not match.', 'error')
            else:
                flash('Current password is incorrect.', 'error')

        return redirect(url_for('settings'))

    return render_template('dashboard/dashboard_settings.html', user=user)

@app.route("/interviews")
def interviews():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    user_id = session['user_id']
    user = User.query.get(user_id)
    interviews = Interview.query.filter_by(user_id=user_id).all()
    return render_template('dashboard/dashboard_interviews.html', user=user, interviews=interviews, date_today = datetime.utcnow().date())

@app.route('/help-center')
def helpcenter():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user = User.query.get(session['user_id'])
    return render_template('dashboard/dashboard_help_center.html', user=user)

@app.route('/contact', methods=['GET', 'POST'])
def contact():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user = User.query.get(session['user_id'])

    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        message = request.form.get('message')

        flash('Thank you for contacting us! We will respond soon.', 'success')
        return redirect(url_for('contact'))

    return render_template('dashboard/dashboard_contact.html', user=user)

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email')
        user = User.query.filter_by(email=email).first()
        
        if user:
            temp_password = ''.join(random.choices(string.ascii_letters + string.digits, k=8))
            user.password = generate_password_hash(temp_password)
            db.session.commit()
            flash(f"Your temporary password is: {temp_password}", "success")
        else:
            flash("Email not found.", "danger")
        
        return redirect(url_for('login'))

    return render_template('forgot_password.html')


@app.route('/analytics')
def analytics():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    user = User.query.get(session['user_id'])
    total_interviews = Interview.query.count()
    completed_interviews = Interview.query.filter_by(status='Completed').count()
    pending_interviews = Interview.query.filter_by(status='Pending').count()

    recent_interviews = Interview.query.order_by(Interview.created_at.desc()).limit(5).all()

    monthly_counts = (
        db.session.query(func.extract('month', Interview.created_at).label('month'), func.count(Interview.id))
        .group_by('month')
        .order_by('month')
        .all()
    )
    months_labels = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']
    monthly_data = [0]*12
    for month, count in monthly_counts:
        monthly_data[int(month)-1] = count

    today = datetime.utcnow()
    week_labels = []
    completion_data = []
    for i in range(4, 0, -1):
        week_start = today - timedelta(days=i*7)
        week_end = week_start + timedelta(days=7)
        week_labels.append(f"Week {5-i}")
        total_week = Interview.query.filter(Interview.created_at.between(week_start, week_end)).count()
        completed_week = Interview.query.filter(Interview.created_at.between(week_start, week_end), Interview.status=='Completed').count()
        completion_rate = round((completed_week/total_week)*100,2) if total_week else 0
        completion_data.append(completion_rate)

    return render_template(
        'dashboard/dashboard_analytics.html',
        total_interviews=total_interviews,
        completed_interviews=completed_interviews,
        pending_interviews=pending_interviews,
        recent_interviews=recent_interviews,
        months_labels=months_labels,
        monthly_data=monthly_data,
        week_labels=week_labels,
        completion_data=completion_data,
        user=user
    )

@app.route('/create_interview', methods=['GET', 'POST'])
def create_interview():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user = User.query.get(session['user_id'])

    if request.method == 'POST':
        title = request.form.get('title')
        domain = request.form.get('domain')
        duration = request.form.get('duration')
        description = request.form.get('description')
        interview = Interview(
            user_id=user.id,
            title=title,
            domain=domain,
            duration=duration,
            description=description,
            status = "Pending"
        )
        db.session.add(interview)
        db.session.commit()

        flash('Interview created successfully!', 'success')
        return redirect(url_for('dashboard'))

    return redirect(url_for('dashboard'))
import json

@app.route("/interview/<int:interview_id>")
def view_interview(interview_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    user = User.query.get(session['user_id'])
    interview = Interview.query.get_or_404(interview_id)
    attempts = Attempt.query.filter_by(interview_id=interview.id).all()
    return render_template(
        "interview/interview_view.html",
        interview=interview,
        attempts=attempts,
        user=user
    )


@app.route("/interview/<int:interview_id>/upload_resume", methods=["POST"])
def upload_resume(interview_id):
    file = request.files["resume"]
    if file:
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        file.save(filepath)

        # Extract text from the PDF
        text = extract_text_from_pdf(filepath)

        # Extract skills using Gemini
        skills = extract_skills_with_gemini(text)

        # Update the interview with skills (but not the file path)
        interview = Interview.query.get_or_404(interview_id)
        interview.resume_text = text
        interview.skills = skills
        db.session.commit()

        # Delete the uploaded PDF file
        os.remove(filepath)

        flash(f"Resume processed! Skills extracted: {interview.skills}", "success")
    return redirect(url_for("view_interview", interview_id=interview_id))

@app.route('/delete_interview/<int:interview_id>', methods=['POST'])
def delete_interview(interview_id):
    interview = Interview.query.get_or_404(interview_id)
    db.session.delete(interview)
    db.session.commit()
    flash('Interview deleted successfully!', 'success')
    return redirect(url_for('dashboard'))

@app.route("/interview/<int:interview_id>/take", methods=["GET", "POST"])
def take_interview(interview_id):
    if 'user_id' not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))
    user = User.query.get(session['user_id'])
    interview = Interview.query.get_or_404(interview_id)
    if not interview.resume_text:
        flash("You must upload the candidate's resume before starting the interview.", "danger")
        return redirect(url_for("view_interview", interview_id=interview_id))


    if request.method == "POST":
        new_attempt = Attempt(
            interview_id=interview_id,
            attempted_at=datetime.utcnow(),
            total_score=0,
        )
        interview.status = "Completed"
        db.session.add(new_attempt)
        db.session.commit()

        flash("Interview attempt started!", "success")
        return redirect(url_for("run_attempt_page", attempt_id=new_attempt.id))
    return render_template("interview/take_interview.html", interview=interview, user=user)

@app.route("/interview/<int:interview_id>/edit", methods=["GET", "POST"])
def edit_interview(interview_id):
    if 'user_id' not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))
    user = User.query.get(session['user_id'])

    interview = Interview.query.get_or_404(interview_id)

    if interview.user_id != session['user_id']:
        flash("You are not allowed to edit this interview.", "danger")
        return redirect(url_for("interviews"))

    if request.method == "POST":
        interview.title = request.form.get("title")
        interview.domain = request.form.get("domain")
        interview.duration = request.form.get("duration")
        interview.description = request.form.get("description")

        db.session.commit()
        flash("Interview updated successfully!", "success")
        return redirect(url_for("view_interview", interview_id=interview.id))

    return render_template("interview/edit_interview.html", interview=interview, user=user)

@app.route("/attempt/<int:attempt_id>")
def view_attempt(attempt_id):
    if 'user_id' not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))
    user = User.query.get(session['user_id'])
    attempt = Attempt.query.get_or_404(attempt_id)
    interview = Interview.query.get_or_404(attempt.interview_id)
    questions_answers = QuestionAnswer.query.filter_by(attempt_id=attempt_id).all()
    print(attempt.total_score)
    return render_template("interview/view_attempt.html", attempt=attempt, interview=interview, user=user, questions_answers=questions_answers)

def generate_with_gemini(prompt, model):
    try:
        model_instance = genai.GenerativeModel(model_name=model)
        response = model_instance.generate_content(prompt)
        return response.text
    except Exception as e:
        print(f"Gemini error: {e}")
        return "AI error occurred."

@app.route('/api/get_question', methods=['POST'])
def get_question():
    try:
        data = request.get_json()
        interview_id = data.get("interview_id")
        attempt_id = data.get("attempt_id")

        interview = Interview.query.get_or_404(interview_id)
        domain = interview.domain
        skills = interview.skills.split(", ") if interview.skills else []

        prompt = f"""
        You are an expert interviewer.
        Generate 1 medium-level question on {domain}.
        Relate to these skills if possible: {', '.join(skills)}.
        Only give question text.
        """
        question_text = generate_with_gemini(prompt, model=QUESTION_MODEL)

        qa = QuestionAnswer(attempt_id=attempt_id, question=question_text, answer="")
        db.session.add(qa)
        db.session.commit()

        return jsonify({"success": True, "question_id": qa.id, "question": question_text})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/api/submit_answer', methods=['POST'])
def submit_answer():
    try:
        data = request.get_json()
        qa_id = data.get("question_id")
        answer_text = data.get("answer", "")

        qa = QuestionAnswer.query.get_or_404(qa_id)
        qa.answer = answer_text

        eval_prompt = f"""
        Question: {qa.question}
        Candidate Answer: {qa.answer}
        Score out of 10 and give short 2-line feedback.
        Format:
        Score: <number>/10
        Feedback: <text>
        """
        evaluation = generate_with_gemini(eval_prompt, model=EVALUATION_MODEL)

        try:
            score_part = evaluation.split("Score:")[1].split("Feedback:")[0].replace("/10", "").strip()
            feedback_part = evaluation.split("Feedback:")[1].strip()
            qa.score = float(score_part)
            qa.feedback = feedback_part
        except:
            qa.score = 0
            qa.feedback = evaluation

        db.session.commit()
        return jsonify({"success": True, "score": qa.score, "feedback": qa.feedback})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/run_attempt", methods=["POST"])
def run_attempt():
    if 'user_id' not in session:
        return jsonify({"success": False, "error": "Login required"}), 401

    data = request.get_json()
    interview_id = data.get("interview_id")
    if not interview_id:
        return jsonify({"success": False, "error": "Missing interview_id"}), 400

    user = db.session.get(User, session['user_id'])
    if not user:
        return jsonify({"success": False, "error": "User not found"}), 404

    attempt = Attempt(interview_id=interview_id, total_score=0)
    db.session.add(attempt)
    db.session.commit()

    return jsonify({"success": True, "attempt_id": attempt.id})

@app.route("/attempt/<int:attempt_id>/run", methods=["GET"])
def run_attempt_page(attempt_id):
    if 'user_id' not in session:
        flash("Please login first.", "warning")
        return redirect(url_for("login"))

    user = db.session.get(User, session['user_id'])
    attempt = Attempt.query.get_or_404(attempt_id)
    interview = Interview.query.get_or_404(attempt.interview_id)

    return render_template(
        "interview/run_interview.html",
        attempt=attempt,
        interview=interview,
        user=user
    )


@app.route("/api/finish_interview", methods=["POST"])
def finish_interview_api():
    data = request.get_json()
    attempt_id = data.get("attempt_id")
    if not attempt_id:
        return jsonify({"success": False, "error": "Missing attempt_id"}), 400

    attempt = Attempt.query.get(attempt_id)
    if not attempt:
        return jsonify({"success": False, "error": "Attempt not found"}), 404

    total_score = db.session.query(db.func.sum(QuestionAnswer.score)) \
                            .filter(QuestionAnswer.attempt_id == attempt_id) \
                            .scalar() or 0
    num_questions = db.session.query(db.func.count(QuestionAnswer.id)) \
                            .filter(QuestionAnswer.attempt_id == attempt_id) \
                            .scalar() or 0

    max_score = num_questions * 10
    attempt.total_score = total_score/max_score * 100
    db.session.commit()

    return jsonify({"success": True, "total_score": total_score})

if __name__ == '__main__':
    app.run(debug=True)