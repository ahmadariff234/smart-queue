import secrets
import sqlite3
from functools import wraps
from getpass import getpass
from pathlib import Path

from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from camera import ChairCamera
from telegram_notifier import load_telegram

ROOT = Path(__file__).resolve().parent
SERVICES = {"A": ("Pergigian", 1), "B": ("Saringan Kesihatan", 2), "C": ("Psikologi & Kaunseling", 3)}
MINUTES_PER_TICKET = 5


def create_app(database=ROOT / "giliran.sqlite3", camera=None):
    app = Flask(__name__)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=16384)
    camera = camera if camera is not None else ChairCamera(ROOT.parent / "best.pt")
    app.extensions["chair_camera"] = camera
    telegram = load_telegram(ROOT / ".env.telegram", app.logger)
    app.jinja_env.globals["telegram_enabled"] = telegram is not None

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(database, timeout=10)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    with app.app_context():
        db().executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tickets (
              id INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, category TEXT NOT NULL,
              number INTEGER NOT NULL, name TEXT NOT NULL, phone TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'waiting', UNIQUE(category, number)
            );
        """)
        with db():
            db().execute("INSERT OR IGNORE INTO settings VALUES ('secret', ?)", (secrets.token_hex(32),))
        app.secret_key = db().execute("SELECT value FROM settings WHERE key='secret'").fetchone()[0]

    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    app.jinja_env.globals.update(csrf=csrf, services=SERVICES,
                                 statuses={"waiting": "Menunggu", "called": "Giliran anda", "done": "Selesai"})

    @app.before_request
    def verify_form():
        if request.method == "POST":
            expected = session.get("csrf")
            if not expected or not secrets.compare_digest(expected, request.form.get("csrf", "")):
                abort(400)

    @app.after_request
    def private_cache(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def protected(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not session.get("admin"):
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapper

    def ticket_number(ticket):
        return f"{ticket['category']}{ticket['number']:03d}" if ticket else None

    app.jinja_env.globals["ticket_number"] = ticket_number

    def lookup(token):
        ticket = db().execute("SELECT * FROM tickets WHERE token=?", (token,)).fetchone()
        if ticket is None:
            abort(404)
        return ticket

    def board():
        calls = db().execute("SELECT * FROM tickets WHERE status='called'")
        current = dict.fromkeys(SERVICES)
        for ticket in calls:
            current[ticket["category"]] = ticket_number(ticket)
        return current

    @app.route("/", methods=["GET", "POST"])
    def index():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            phone = request.form.get("phone", "").strip()
            category = request.form.get("category", "")
            if not (0 < len(name) <= 100 and 0 < len(phone) <= 32 and category in SERVICES):
                flash("Semak nama, nombor telefon dan kategori.")
                return render_template("index.html"), 400
            token = secrets.token_urlsafe(24)
            with db():
                db().execute("BEGIN IMMEDIATE")
                db().execute("""
                    INSERT INTO tickets (category, number, token, name, phone)
                    SELECT ?, COALESCE(MAX(number),0)+1, ?, ?, ? FROM tickets WHERE category=?
                """, (category, token, name, phone, category))
                if telegram:
                    registered_number = ticket_number(lookup(token))
            if telegram:
                service, counter = SERVICES[category]
                telegram.send_registration(registered_number, service, counter, name=name, phone=phone)
            return redirect(url_for("display", token=token))
        return render_template("index.html")

    @app.get("/display/<token>")
    def display(token):
        return render_template("display.html", ticket=lookup(token))

    @app.get("/api/ticket/<token>")
    def ticket_status(token):
        ticket = lookup(token)
        ahead = db().execute("""
            SELECT COUNT(*) FROM tickets WHERE category=? AND number<? AND status IN ('waiting','called')
        """, (ticket["category"], ticket["number"])).fetchone()[0]
        return jsonify(status=ticket["status"], minutes=ahead * MINUTES_PER_TICKET if ticket["status"] == "waiting" else 0,
                       chairs=camera.status()["chairs"])

    @app.get("/public-display")
    def public_display():
        return render_template("public_display.html", current=board())

    @app.get("/api/board")
    def public_board():
        return jsonify(board())

    @app.route("/admin/login", methods=["GET", "POST"])
    def login():
        if session.get("admin"):
            return redirect(url_for("admin_home"))
        if request.method == "POST":
            password = request.form.get("password", "")
            saved = db().execute("SELECT value FROM settings WHERE key='admin_hash'").fetchone()
            if request.form.get("username", "").strip() == "admin" and saved and check_password_hash(saved[0], password):
                session.clear()
                session["admin"] = True
                return redirect(url_for("admin_home"))
            flash("Nama pengguna atau kata laluan salah.")
            return render_template("login.html"), 401
        return render_template("login.html")

    @app.post("/admin/logout")
    @protected
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/admin/home")
    @protected
    def admin_home():
        return render_template("admin_home.html", camera=camera.status())

    @app.get("/admin")
    @protected
    def admin():
        tickets = db().execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()
        return render_template("admin.html", current=board(), tickets=tickets)

    @app.post("/admin/queue/<action>")
    @protected
    def queue(action):
        category = request.form.get("category", "")
        if action not in ("call", "done", "reset") or (action != "reset" and category not in SERVICES):
            abort(400)
        called_number = None
        with db():
            db().execute("BEGIN IMMEDIATE")
            if action == "reset":
                removed_count = db().execute("DELETE FROM tickets").rowcount
                flash("Sistem giliran telah direset.")
            elif action == "done":
                result = db().execute("UPDATE tickets SET status='done' WHERE category=? AND status='called'", (category,))
                flash("Rawatan ditanda selesai." if result.rowcount else "Tiada giliran aktif.")
            else:
                active = db().execute("SELECT 1 FROM tickets WHERE category=? AND status='called'", (category,)).fetchone()
                if active:
                    flash("Tanda rawatan semasa selesai sebelum panggil giliran seterusnya.")
                else:
                    waiting = db().execute("SELECT * FROM tickets WHERE category=? AND status='waiting' ORDER BY number LIMIT 1", (category,)).fetchone()
                    if waiting:
                        db().execute("UPDATE tickets SET status='called' WHERE id=?", (waiting["id"],))
                        called_number = ticket_number(waiting)
                        flash(f"Giliran {called_number} dipanggil.")
                    else:
                        flash("Tiada giliran menunggu untuk kaunter ini.")
        if telegram and action == "reset":
            if not telegram.send_reset(removed_count):
                flash("Penghantaran notifikasi reset Telegram tidak dapat disahkan.")
        elif telegram and called_number:
            service, counter = SERVICES[category]
            if not telegram.send_turn(called_number, service, counter):
                flash("Giliran dipanggil. Penghantaran notifikasi Telegram tidak dapat disahkan.")
        return redirect(url_for("admin"))

    @app.get("/api/camera")
    @protected
    def camera_status():
        return jsonify(camera.status())

    @app.get("/admin/feed")
    @protected
    def feed():
        return Response(camera.frames(), mimetype="multipart/x-mixed-replace; boundary=frame")

    def setup_admin():
        with app.app_context():
            if db().execute("SELECT 1 FROM settings WHERE key='admin_hash'").fetchone():
                return
            print("Tetapan pertama | Nama pengguna admin")
            while True:
                password = getpass("Cipta kata laluan admin (sekurang-kurangnya 8 aksara): ")
                if len(password) >= 8 and password == getpass("Ulang kata laluan: "):
                    break
                print("Kata laluan tidak sepadan atau terlalu pendek.")
            with db():
                db().execute("INSERT OR IGNORE INTO settings VALUES ('admin_hash', ?)", (generate_password_hash(password),))

    app.setup_admin = setup_admin
    return app


if __name__ == "__main__":
    from argparse import ArgumentParser
    from share import run

    parser = ArgumentParser(description="Mulakan Klinik Smart Queue.")
    parser.add_argument("--local-only", action="store_true", help="Jalankan website tanpa pautan internet.")
    parser.add_argument("--no-browser", action="store_true", help="Jangan buka tab pelayar secara automatik.")
    args = parser.parse_args()
    run(create_app(), ROOT, online=not args.local_only, open_tabs=not args.no_browser)

