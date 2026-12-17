"""Standalone, disposable portfolio server. Never use for actual shop records."""
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
from contextlib import closing
from datetime import date
from pathlib import Path

from flask import g, redirect, request, session
from jinja2 import ChoiceLoader, DictLoader


def seed(shop):
    import business
    from security import create_employee

    shop.init_db()
    with closing(shop.get_db_connection()) as db, db:
        uid = create_employee(db, "visitor", "Demo visitor", secrets.token_urlsafe(32), "staff")
        version = db.execute("SELECT session_version FROM employees WHERE id=?", (uid,)).fetchone()[0]
        db.execute("""UPDATE shop_profile SET name='Motor City Demo', address='Sample workspace',
                   phone='', email='', document_note='Sample only. No payment is due.'""")
    identity = dict(employee_id=uid, employee_version=version)
    client = shop.app.test_client()
    url = "https://localhost"
    token = secrets.token_hex(32)
    with client.session_transaction(base_url=url) as state:
        state.update(identity, request_csrf=token)
    examples = [
        ("Jordan Lee", "2020", "Honda", "Accord", "Front bumper cover", "385", "3.5", "Completed"),
        ("Casey Reed", "2022", "Ford", "Escape", "Left rear door molding", "115", "1.2", "In progress"),
        ("Avery Lane", "2021", "Toyota", "Camry", "Right mirror assembly", "260", "1.5", "Draft"),
    ]
    for i, (name, year, make, model, part, price, hours, status) in enumerate(examples, 1):
        work = f"Replace {part.lower()} and verify fit."
        form = dict(customer_name=name, phone=f"313-555-010{i}", vehicle_year=year,
                    vehicle_make=make, vehicle_model=model, repair_description=work,
                    tax_parts="1", tax_rate="6", extra_costs="0", _request_csrf=token)
        form.update({"part_name[]": part, "part_type[]": "OEM", "quantity[]": "1",
                     "part_cost[]": price, "price_source[]": "Manual / unverified",
                     "operation_description[]": work, "operation_category[]": "Body",
                     "operation_hours[]": hours, "operation_rate[]": "95"})
        response = client.post("/create", base_url=url, data=form)
        if response.location != f"/estimate/{i}":
            raise RuntimeError(f"Could not create sample estimate {i}")
        with closing(shop.get_db_connection()) as db, db:
            if status != "Draft":
                shop.record_status(db, i, status, "Sample repair")
                approval = dict(scope_hash=business.scope_hash(business.snapshot(db, i)),
                                confirm="yes", authorized_by=name, method="Written",
                                reference="Fictional authorization")
                business.authorize(db, i, approval)
                if status == "Completed":
                    invoice = business.issue(db, i, approval)
                    business.add_payment(db, invoice, dict(amount="200", method="Cash",
                                                          paid_on=date.today().isoformat()))
    return identity


class VisitorDatabase:
    """Resolve every SQLite connection against the active Flask request."""
    def __fspath__(self):
        return str(g.demo_file)


def demo_templates(app):
    loader = app.jinja_loader
    base = loader.get_source(app.jinja_env, "base.html")[0]
    home = loader.get_source(app.jinja_env, "index.html")[0]
    base = base.replace('''<a href="{{ url_for('change_password') }}">My account</a>''', "")
    base = base.replace(">Sign out<", ">Reset demo<").replace("</head>", """
    <style>
      .assistant-box, button[onclick="decodeVin()"] {display:none!important}
      .demo-info {background:#e6f5f3;color:#124946;border-left:4px solid #18867a;
                  padding:12px 16px;margin-bottom:20px;line-height:1.5;border-radius:6px}
    </style></head>""")
    marker = '<main class="container" id="main-content">'
    base = base.replace(marker, marker + """
      <div class="demo-info" role="note"><strong>Portfolio demo</strong> &middot;
      Use fictional data only. Changes are temporary and expire after 30 minutes of inactivity.
      AI, photos and VIN lookup are disabled.</div>""")
    home = home.replace("Enter vehicle details, decode a VIN, build your parts and labor breakdown, and use AI to assist with your review.",
                        "Build an itemized estimate, record approval and track the invoice balance.")
    app.jinja_loader = ChoiceLoader([DictLoader({"base.html": base, "index.html": home,
        "description_helper.html": "", "ai_workbench.html": ""}), loader])
    app.jinja_env.cache.clear()


def create_demo():
    if "app" in sys.modules:
        raise RuntimeError("Start portfolio.py in its own process.")
    directory = tempfile.TemporaryDirectory(prefix="repair-demo-")
    root = Path(directory.name)
    template = root / "seed.db"
    hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "")
    os.environ.update(REPAIR_DB_PATH=str(template), PYTHON_DOTENV_DISABLED="1",
                      FLASK_SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32),
                      REPAIR_ALLOWED_HOSTS="localhost,127.0.0.1," + hostname,
                      REPAIR_HTTPS="1" if hostname else "0",
                      GEMINI_API_KEY="", OPENAI_API_KEY="", VEHICLE_DATABASES_API_KEY="")
    import app as shop
    from security import ADMIN_ONLY
    app = shop.app
    app.extensions["portfolio_root"] = directory
    app.config.update(SESSION_COOKIE_NAME="repair_demo", MAX_CONTENT_LENGTH=131072)
    demo_templates(app)
    lock = threading.Lock()
    visitors = {}

    @app.get("/healthz")
    def health():
        return "ok"

    def prepare():
        endpoint = request.endpoint
        if endpoint == "health":
            return health()
        if endpoint == "static":
            return None
        if endpoint is None:
            return "Page unavailable", 404
        if endpoint == "login":
            return redirect("/")
        if request.path.startswith("/api/") or endpoint in ADMIN_ONLY or endpoint == "change_password":
            return {"success": False, "message": "Unavailable in the public demo."}, 403
        with lock:
            now = time.monotonic()
            for key, record in list(visitors.items()):
                if not record["busy"] and now - record["last"] >= 1800:
                    shutil.rmtree(root / key)
                    del visitors[key]
            key = session.get("demo_id")
            if key not in visitors:
                if request.method not in ("GET", "HEAD"):
                    return "Demo expired. Return to the homepage.", 403
                if endpoint != "index":
                    return redirect("/")
                if len(visitors) >= 64:
                    idle = [k for k, v in visitors.items() if not v["busy"]]
                    if not idle:
                        return "Demo busy. Please retry shortly.", 503
                    oldest = min(idle, key=lambda k: visitors[k]["last"])
                    shutil.rmtree(root / oldest)
                    del visitors[oldest]
                key = secrets.token_hex(24)
                (root / key).mkdir()
                shutil.copyfile(template, root / key / "demo.db")
                visitors[key] = {"last": now, "busy": 0}
                session.clear()
                session.update(identity, demo_id=key)
            path = root / key / "demo.db"
            if request.method == "POST" and endpoint != "logout" and path.stat().st_size > 2_000_000:
                return "Demo storage full. Reset the demo to continue.", 413
            visitors[key]["busy"] += 1
            g.demo_key = key
            g.demo_file = path

    # Run before the existing employee, role and CSRF checks.

    @app.teardown_request
    def release(error):
        key = g.pop("demo_key", None)
        if key:
            with lock:
                record = visitors[key]
                record["busy"] -= 1
                record["last"] = time.monotonic()
                if not record["busy"] and "demo_id" not in session:
                    shutil.rmtree(root / key)
                    del visitors[key]
    identity = seed(shop)
    shop.DB_PATH = VisitorDatabase()
    app.before_request_funcs[None].insert(0, prepare)
    return app


if __name__ == "__main__":
    from waitress import serve
    serve(create_demo(), host="0.0.0.0" if os.getenv("RENDER") else "127.0.0.1",
          port=int(os.getenv("PORT", "10000")), threads=4, max_request_body_size=131072)
