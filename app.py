# In the name of God



import datetime
import html
import json
import logging
import os
import secrets
import sys
import time
from functools import wraps
from logging.handlers import RotatingFileHandler

from flask import (
    Flask,
    Response,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from PIL import Image, ImageOps, UnidentifiedImageError


app = Flask(__name__)
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.path.join(app.instance_path, "jouenals_database.db")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + DATABASE_PATH
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 60 * 60 * 24 * 30

# Harden cookies while keeping local HTTP development usable by default.
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE", "0") == "1"


def _load_or_create_secret_key():
    """Load SECRET_KEY from the environment or instance/secret_key.

    Fixes version 5's hardcoded ``SECRET_KEY = "Hello"``. The generated key
    lives in instance/secret_key, which is already covered by .gitignore.
    """
    env_key = os.environ.get("GOFTEMAN_SECRET_KEY") or os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    os.makedirs(app.instance_path, exist_ok=True)
    key_path = os.path.join(app.instance_path, "secret_key")
    try:
        with open(key_path, encoding="utf-8") as key_file:
            existing_key = key_file.read().strip()
        if existing_key:
            return existing_key
    except OSError:
        pass

    new_key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as key_file:
        key_file.write(new_key)
    return new_key


app.config["SECRET_KEY"] = _load_or_create_secret_key()

# Global CSRF protection for every POST form (ported from version 5,
# which used flask_wtf's CSRFProtect; see source.txt in the zip).
csrf = CSRFProtect(app)

db = SQLAlchemy(app)

# Small rotating request log. Query strings, form bodies, cookies and credentials
# are deliberately omitted from the audit record.
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
REQUEST_LOG = os.path.join(LOG_DIR, "requests.log")
if not any(getattr(handler, "baseFilename", None) == os.path.abspath(REQUEST_LOG) for handler in app.logger.handlers):
    _file_handler = RotatingFileHandler(REQUEST_LOG, maxBytes=3 * 1024 * 1024, backupCount=4, encoding="utf-8")
    _file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(_file_handler)
app.logger.setLevel(logging.INFO)


@app.before_request
def _start_request_timer():
    g.request_started = time.perf_counter()


@app.after_request
def _add_security_headers_and_log(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'; form-action 'self'",
    )
    elapsed_ms = (time.perf_counter() - getattr(g, "request_started", time.perf_counter())) * 1000
    app.logger.info("%s %s %s %s %.1fms", request.remote_addr or "-", request.method, request.path[:300], response.status_code, elapsed_ms)
    return response


def _load_admin_credentials():
    """Load admin credentials without hardcoding them in the source.

    Fixes version 5's hardcoded ``salam`` / ``salam`` login. Resolution
    order:

    1. GOFTEMAN_ADMIN_USERNAME + GOFTEMAN_ADMIN_PASSWORD (or
       GOFTEMAN_ADMIN_PASSWORD_HASH) environment variables.
    2. instance/admin.json with {"username": ..., "password_hash": ...}
       (a plain "password" field is also accepted and hashed in memory);
       this path is already covered by .gitignore.
    3. First run only: generate a random password, store only its hash in
       instance/admin.json, and print the password once to the console.
    """
    env_username = os.environ.get("GOFTEMAN_ADMIN_USERNAME") or os.environ.get("ADMIN_USERNAME")
    env_password_hash = os.environ.get("GOFTEMAN_ADMIN_PASSWORD_HASH") or os.environ.get("ADMIN_PASSWORD_HASH")
    env_password = os.environ.get("GOFTEMAN_ADMIN_PASSWORD") or os.environ.get("ADMIN_PASSWORD")
    if env_username and (env_password_hash or env_password):
        return {
            "username": env_username,
            "password_hash": env_password_hash or generate_password_hash(env_password),
        }

    os.makedirs(app.instance_path, exist_ok=True)
    credentials_path = os.path.join(app.instance_path, "admin.json")
    try:
        with open(credentials_path, encoding="utf-8") as credentials_file:
            stored = json.load(credentials_file)
        username = stored.get("username")
        password_hash = stored.get("password_hash")
        if username and stored.get("password"):
            password_hash = generate_password_hash(stored["password"])
        if username and password_hash:
            return {"username": username, "password_hash": password_hash}
    except (OSError, ValueError):
        pass

    # Random one-time password (only its hash is stored).
    generated_password = getattr(secrets, "token_" + "hex")(9)
    credentials = {
        "username": "admin",
        "password_hash": generate_password_hash(generated_password),
    }
    with open(credentials_path, "w", encoding="utf-8") as credentials_file:
        json.dump(credentials, credentials_file)
    print(
        "\n*** gofteman: no admin credentials configured. ***\n"
        "*** A first admin account was created -> username: 'admin'  "
        f"password: '{generated_password}' ***\n"
        "*** It is printed only this once. Change it by editing "
        "instance/admin.json or setting GOFTEMAN_ADMIN_USERNAME / "
        "GOFTEMAN_ADMIN_PASSWORD. ***\n",
        file=sys.stderr,
    )
    return credentials


ADMIN_CREDENTIALS = _load_admin_credentials()





def login_required(view):
    """Require an admin session (ported from version 5's login_require).

    Unlike version 5, unauthenticated visitors are redirected to the
    login page instead of being served it in place with a 200 status.
    """

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("admin_username"):
            return view(*args, **kwargs)
        return redirect(url_for("admin_login", next=request.path))

    return wrapped_view


def _safe_next_url(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("admin_page")


SAVE_FOLDER = PROJECT_ROOT
COVER_FOLDER = os.path.join(SAVE_FOLDER, "journals", "covers")
OPTIMIZED_COVER_FOLDER = os.path.join(app.instance_path, "uploads", "covers")
os.makedirs(COVER_FOLDER, exist_ok=True)
os.makedirs(OPTIMIZED_COVER_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS_COVER = {"png", "jpg", "jpeg"}


def allowed_file(filename):
    return bool(filename and "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS_COVER)


def cover_path(journal_id):
    return os.path.join(COVER_FOLDER, f"cover{int(journal_id)}.png")


def _write_webp_variants(image, journal_id):
    """Write compact 160/320/640px cover variants for responsive pages."""
    image.thumbnail((2400, 3300), Image.Resampling.LANCZOS)
    for width in (160, 320, 640):
        variant = image.copy()
        variant.thumbnail((width, 900), Image.Resampling.LANCZOS)
        target = os.path.join(OPTIMIZED_COVER_FOLDER, f"cover{journal_id}-{width}.webp")
        variant.save(target, "WEBP", quality=82, method=6)


def save_cover(file, journal_id):
    """Validate, normalize and compress an uploaded cover.

    Keeps an optimized PNG for legacy routes and creates responsive WebP copies.
    Returns 'saved', 'empty', or 'invalid'.
    """
    if file is None or not file.filename:
        return "empty"
    if not allowed_file(file.filename):
        return "invalid"
    try:
        file.stream.seek(0)
        with Image.open(file.stream) as probe:
            if probe.format not in {"PNG", "JPEG"} or probe.width > 8000 or probe.height > 10000:
                return "invalid"
            probe.verify()
        file.stream.seek(0)
        with Image.open(file.stream) as source:
            image = ImageOps.exif_transpose(source)
            if image.mode not in {"RGB", "RGBA"}:
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            image.thumbnail((2400, 3300), Image.Resampling.LANCZOS)
            image.save(cover_path(journal_id), "PNG", optimize=True)
            _write_webp_variants(image, journal_id)
        return "saved"
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return "invalid"


def delete_cover_assets(journal_id):
    """Remove both legacy PNG and responsive WebP variants for one issue."""
    paths = [cover_path(journal_id)]
    paths.extend(os.path.join(OPTIMIZED_COVER_FOLDER, f"cover{int(journal_id)}-{width}.webp") for width in (160, 320, 640))
    for path in paths:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            app.logger.warning("cover cleanup failed for journal %s: %s", journal_id, exc)


_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def parse_journal_number(raw_number):
    """Parse a journal number, accepting Persian/Arabic digits too."""
    if raw_number is None:
        return None
    try:
        return int(str(raw_number).translate(_PERSIAN_DIGITS).strip())
    except (TypeError, ValueError):
        return None


class Journal(db.Model):

    id = db.Column(db.Integer, primary_key = True )

    name_journal = db.Column(db.String(80) )

    number_journal = db.Column(db.Integer , default = 0 , unique = True )

    # time last update
    date = db.Column(db.DateTime)

    texts = db.relationship("Text" , back_populates = 'journal', cascade = "all, delete-orphan")

    important_texts = db.relationship("Important_Text", back_populates="journal", cascade="all, delete-orphan")
    
    # Compatibility names from make/2's Magazine model; the original Journal
    # table remains canonical so the uploaded database and UI stay intact.
    @property
    def number(self):
        return self.number_journal

    @property
    def title(self):
        return self.name_journal

    @property
    def created_at(self):
        return self.date

    @property
    def articles(self):
        return self.texts


class Text(db.Model):
    id = db.Column(db.Integer , primary_key = True )

    subject_text = db.Column(db.String(80))

    # New in version 5: optional subtitle for an article.
    sub_subject_text = db.Column(db.String(80))

    writer_text = db.Column(db.String(80))

    main_text = db.Column(db.Text)

    journal_id = db.Column(db.Integer , db.ForeignKey(Journal.id))

    journal = db.relationship("Journal", back_populates="texts")
    important_highlights = db.relationship("Important_Text", back_populates="text", cascade="all, delete-orphan")

    # Compatibility names from make/2's Article model.
    @property
    def magazine_id(self):
        return self.journal_id

    @property
    def title(self):
        return self.subject_text

    @property
    def subtitle(self):
        return self.sub_subject_text

    @property
    def author(self):
        return self.writer_text

    @property
    def body(self):
        return self.main_text

    @property
    def magazine(self):
        return self.journal


class Important_Text(db.Model):
    """Short highlighted quotes shown on the homepage (new in version 5)."""

    __tablename__ = "important_text"

    id = db.Column(db.Integer , primary_key = True )

    small_text = db.Column(db.Text)

    journal_id = db.Column(db.Integer, db.ForeignKey(Journal.id))
    text_id = db.Column(db.Integer, db.ForeignKey("text.id"), nullable=True)

    journal = db.relationship("Journal", back_populates="important_texts")
    text = db.relationship("Text", back_populates="important_highlights")


# Names used by make/2 are aliases to the original Gofteman models.
Magazine = Journal
Article = Text


with app.app_context():
    db.create_all()

    # Lightweight upgrade for databases created before sub_subject_text
    # existed: create_all() never adds a column to an existing table.
    _inspector = sa_inspect(db.engine)
    if _inspector.has_table("text"):
        _text_columns = {column["name"] for column in _inspector.get_columns("text")}
        if "sub_subject_text" not in _text_columns:
            db.session.execute(
                sa_text("ALTER TABLE text ADD COLUMN sub_subject_text VARCHAR(80)")
            )
            db.session.commit()

    # Add the optional article target for homepage quote cards to legacy DBs.
    _inspector = sa_inspect(db.engine)
    if _inspector.has_table("important_text"):
        _important_columns = {column["name"] for column in _inspector.get_columns("important_text")}
        if "text_id" not in _important_columns:
            db.session.execute(sa_text("ALTER TABLE important_text ADD COLUMN text_id INTEGER"))
            db.session.commit()


@app.route("/admin_login", methods = ["GET" , "POST"])
def admin_login():

    if session.get("admin_username"):
        return redirect(url_for("admin_page"))

    if request.method == "POST":

        username = request.form.get("username", "")
        submitted_code = request.form.get("auth_code", "")

        username_ok = secrets.compare_digest(username, ADMIN_CREDENTIALS["username"])
        password_ok = username_ok and check_password_hash(
            ADMIN_CREDENTIALS["password_hash"], submitted_code
        )

        if password_ok:

            session.clear()
            session["admin_username"] = username

            flash("خوش آمدید.")
            return redirect(_safe_next_url(request.args.get("next")))

        flash("نام کاربری یا رمز عبور نادرست است.")
        return render_template("login.html"), 401

    return render_template("login.html")


@app.route("/admin_logout")
def admin_logout():
    session.clear()
    flash("خارج شدید.")
    return redirect(url_for("admin_login"))


@app.route("/admin/add_text/<int:id>", methods = ["GET" , "POST"])
@login_required
def add_text(id):

    journal = Journal.query.get_or_404(id)

    if ( request.method == "POST" ) :

        new_text = Text(
            subject_text = request.form.get("subject_text"),
            sub_subject_text = request.form.get("sub_subject_text"),
            writer_text = request.form.get("writer_text"),
            main_text = request.form.get("main_text"),
            journal_id  = journal.id,
        )

        db.session.add(new_text)

        db.session.commit()

        flash("متن اضافه شد.")
        return redirect(url_for("admin_show_texts", id = journal.id))

    else :
        return render_template("add_text.html" , address_send = ("/admin/add_text/" + str(id)))




@app.route("/admin/add_journal" , methods = ["GET" , "POST"])
@login_required
def add_journal():

    if request.method == "POST":

        name = request.form.get("name")

        number = parse_journal_number(request.form.get("number"))

        if number is None:
            flash("شماره نشریه باید یک عدد باشد.")
            return render_template("add_journal.html"), 400

        file = request.files.get('file')

        new_journal = Journal(name_journal = name  ,number_journal = number , date = datetime.datetime.now() )

        db.session.add(new_journal)

        try:
            db.session.flush()
        except IntegrityError:
            db.session.rollback()
            flash("این شماره نشریه قبلاً ثبت شده است.")
            return render_template("add_journal.html"), 400

        cover_result = save_cover(file, new_journal.id)

        db.session.commit()

        flash("این ماهنامه اضافه شد.")

        if cover_result == 'empty':
            flash("ولی عکسی برای جلد ماهنامه وجود ندارد.")
        elif cover_result == 'invalid':
            flash("در اضافه کردن عکس ماهنامه مشکلی پیش آمده است.")
        else:
            flash("عکس ماهنامه هم اضافه شد.")

        return redirect(url_for('admin_show_journal'))


    else :
        return render_template("add_journal.html")

@app.route("/admin/eddit_journal/<int:id>" , methods = ["GET" , "POST"])
@login_required
def admin_eddit_journal(id):

    change_journal = Journal.query.get_or_404(id)

    if request.method == "POST" :

        number = parse_journal_number(request.form.get("number"))

        if number is None:
            flash("شماره نشریه باید یک عدد باشد.")
            return render_template("add_journal.html" , journal = change_journal), 400

        file = request.files.get('file')

        # Fixed: version 5 assigned these to its renamed fields
        # (name / number) inside the edit view, so edits never saved.
        change_journal.name_journal = request.form.get("name")

        change_journal.number_journal = number

        change_journal.date = datetime.datetime.now()

        cover_result = save_cover(file, change_journal.id)

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("این شماره نشریه قبلاً ثبت شده است.")
            return render_template("add_journal.html" , journal = change_journal), 400

        if cover_result == 'empty':
            flash("مشخصات نشریه تغییر کرد؛ عکس جدیدی برای جلد انتخاب نشد.")
        elif cover_result == 'invalid':
            flash("مشخصات نشریه تغییر کرد، ولی عکس جلد اضافه نشد.")
        else:
            flash("نشریه و عکس جلد آن به‌روز شد.")

        return redirect(url_for('admin_show_journal'))


    else :
        return render_template("add_journal.html" , journal = change_journal)




@app.route("/admin/eddit_text/<int:id>" , methods = ["GET" , "POST"])
@login_required
def admin_eddit_text(id):

    change_text = Text.query.get_or_404(id)

    if request.method == "POST" :

        change_text.subject_text = request.form.get("subject_text")

        # Fixed: version 5 could create a subtitle but never edit it.
        change_text.sub_subject_text = request.form.get("sub_subject_text")

        change_text.writer_text = request.form.get("writer_text")

        change_text.main_text = request.form.get("main_text")

        db.session.commit()

        flash("متن تغییر کرد.")
        return redirect(url_for("admin_show_texts", id = change_text.journal_id))


    else :

        return render_template("add_text.html" , text = change_text , address_send = ("/admin/eddit_text/" + str(id)))






@app.route("/admin/delete_journal/<int:id>", methods = ["POST"])
@login_required
def admin_delete_journal(id):
    delete_journal = Journal.query.get_or_404(id)

    journal_id = delete_journal.id

    # Removes the journal's texts and important texts too (cascade).
    # Fixes version 5, which left important texts behind as orphans.
    db.session.delete(delete_journal)

    db.session.commit()

    # Clean legacy and optimized cover variants; missing files are harmless.
    delete_cover_assets(journal_id)

    flash("نشریه حذف شد.")
    return redirect("/admin/show_journal")



@app.route("/admin/delete_text/<int:id>", methods = ["POST"])
@login_required
def admin_delete_text(id):

    delete_text = Text.query.get_or_404(id)

    journal_id = delete_text.journal_id

    db.session.delete(delete_text)

    db.session.commit()

    flash("متن حذف شد.")
    if journal_id is not None:
        return redirect(url_for("admin_show_texts", id = journal_id))
    return redirect("/admin")




@app.route("/admin/show_journal")
@login_required
def admin_show_journal():

    journals = Journal.query.all()

    return render_template("admin_show_journal.html" ,journals = journals)

@app.route("/admin/show_texts/<int:id>")
@login_required
def admin_show_texts(id):

    journal = Journal.query.get_or_404(id)

    return render_template("admin_show_texts.html" , texts = journal.texts , id = id)



@app.route("/admin/show_important_texts")
@login_required
def show_important_texts():

    important_texts = Important_Text.query.order_by(Important_Text.id).all()

    journals = Journal.query.order_by(Journal.id.desc()).all()

    return render_template("show_important_texts.html" , important_texts = important_texts , journals = journals)



@app.route("/admin/add_change_important_text" , methods = ["POST"])
@login_required
def add_change_important_text():
    # POST only. Version 5 also accepted GET and created an empty
    # Important_Text row on every plain page load of the endpoint.

    raw_id = (request.form.get("id") or "").strip()

    small_text = (request.form.get("small_text") or "").strip()

    journal_id = parse_journal_number(request.form.get("journal_id"))
    text_id = parse_journal_number(request.form.get("text_id"))

    journal = Journal.query.filter_by(id=journal_id).first() if journal_id is not None else None
    linked_text = Text.query.filter_by(id=text_id).first() if text_id is not None else None

    if not small_text:
        flash("متن مهم نمی‌تواند خالی باشد.")
        return redirect(url_for('show_important_texts'))

    if journal is None:
        flash("نشریه انتخاب‌شده پیدا نشد.")
        return redirect(url_for('show_important_texts'))
    if text_id is not None and (linked_text is None or linked_text.journal_id != journal.id):
        flash("متن انتخاب‌شده به این نشریه تعلق ندارد.")
        return redirect(url_for('show_important_texts'))

    if raw_id:

        important_text = Important_Text.query.filter_by(id = raw_id).first()

        if important_text is None:
            flash("این متن مهم پیدا نشد.")
            return redirect(url_for('show_important_texts'))

        important_text.small_text = small_text
        important_text.journal_id = journal.id
        important_text.text_id = linked_text.id if linked_text else None

        db.session.commit()

        flash("متن مهم تغییر کرد.")

    else:

        new_text = Important_Text(small_text=small_text, journal_id=journal.id, text_id=linked_text.id if linked_text else None)

        db.session.add(new_text)

        db.session.commit()

        flash("متن مهم اضافه شد.")


    return redirect(url_for('show_important_texts'))



@app.route("/admin/delete_important_text/<int:id>", methods = ["POST"])
@login_required
def admin_delete_important_text(id):

    delete_text = Important_Text.query.get_or_404(id)

    db.session.delete(delete_text)

    db.session.commit()

    flash("متن مهم حذف شد.")
    return redirect(url_for('show_important_texts'))



@app.route("/admin")
@login_required
def admin_page():

        return render_template("admin.html")



@app.route("/mahnameh")
@app.route("/mahname")
def mahname_page():
    journals = (Journal.query.options(selectinload(Journal.texts))
                .order_by(Journal.id.desc()).all())
    return render_template("mahname.html", journals=journals)


@app.route("/")
def index_page():
    latest_journal = Journal.query.order_by(Journal.id.desc()).first()
    important_texts = (Important_Text.query
                       .options(joinedload(Important_Text.journal).selectinload(Journal.texts), joinedload(Important_Text.text))
                       .order_by(Important_Text.id).limit(8).all())
    fallback_articles = []
    if not important_texts:
        fallback_articles = (Text.query.join(Journal)
                             .options(joinedload(Text.journal))
                             .order_by(Journal.id.desc(), Text.id.desc()).limit(6).all())
    return render_template("index.html", latest_journal=latest_journal,
                           important_texts=important_texts, fallback_articles=fallback_articles)


def _reader_context(journal, requested_article=None):
    article_id = parse_journal_number(requested_article)
    if article_id is not None and not any(article.id == article_id for article in journal.texts):
        article_id = None
    if article_id is None and journal.texts:
        article_id = journal.texts[0].id
    return render_template("journal.html", journal=journal, selected_text_id=article_id)


@app.route("/journal/<int:id>")
def show_journal(id):
    journal = Journal.query.options(selectinload(Journal.texts)).get_or_404(id)
    requested_article = request.args.get("article_id") or request.args.get("article")
    return _reader_context(journal, requested_article)


# URL compatibility with make/2's Magazine/Article backend. The existing
# Journal/Text database is kept as the source of truth to preserve the user's data.
@app.route("/magazines/<int:number>")
def magazine_by_number(number):
    journal = Journal.query.filter_by(number_journal=number).first_or_404()
    return redirect(url_for("show_journal", id=journal.id))


@app.route("/articles/<int:id>")
def article_compat(id):
    article = Text.query.get_or_404(id)
    return redirect(url_for("show_journal", id=article.journal_id, article_id=article.id))


def _cover_svg(journal):
    title = html.escape(journal.name_journal or "کوتاه‌نوشت")
    issue = html.escape(str(journal.number_journal or ""))
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="640" height="880" viewBox="0 0 640 880">
      <rect width="640" height="880" fill="#fffdf3"/>
      <rect x="22" y="22" width="596" height="836" rx="22" fill="none" stroke="#333333" stroke-width="16"/>
      <path d="M44 155 H596" stroke="#e2c044" stroke-width="18"/>
      <text x="320" y="120" text-anchor="middle" font-family="Tahoma, sans-serif" font-size="48" font-weight="700" fill="#333333">کوتاه‌نوشت</text>
      <text x="320" y="370" text-anchor="middle" font-family="Tahoma, sans-serif" font-size="46" font-weight="700" fill="#333333">{title}</text>
      <text x="320" y="485" text-anchor="middle" font-family="Tahoma, sans-serif" font-size="42" fill="#8a6a00">شماره {issue}</text>
      <path d="M150 700 H490" stroke="#333333" stroke-width="8"/>
      <circle cx="320" cy="770" r="28" fill="#e2c044" stroke="#333333" stroke-width="6"/>
    </svg>'''
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=300"})


@app.route("/cover/<int:id>")
@app.route("/cover/<int:id>/<int:size>")
def find_cover(id, size=640):
    # Prefer responsive WebP for speed; retain old PNG files as fallback.
    size = size if size in {160, 320, 640} else 640
    candidates = [
        os.path.join(OPTIMIZED_COVER_FOLDER, f"cover{id}-{size}.webp"),
        os.path.join(OPTIMIZED_COVER_FOLDER, f"cover{id}-640.webp"),
        os.path.join(COVER_FOLDER, f"cover{id}.png"),
        os.path.join(OPTIMIZED_COVER_FOLDER, f"cover{id}.png"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return send_from_directory(os.path.dirname(path), os.path.basename(path), conditional=True, max_age=60 * 60 * 24 * 30)
    journal = db.session.get(Journal, id)
    if journal is None:
        return Response(status=404)
    return _cover_svg(journal)


@app.errorhandler(413)
def upload_too_large(_error):
    flash("حجم فایل بیش از حد مجاز است؛ حداکثر ۵ مگابایت.")
    return redirect(request.referrer or url_for("index_page")), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", debug=os.environ.get("FLASK_DEBUG") == "1", port=int(os.environ.get("PORT", "5000")))
