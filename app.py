from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
import sqlite3
import os
import urllib.request
import urllib.parse
import json
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from google import genai

app = Flask(__name__)
app.secret_key = "change-this-secret-key"

DB_PATH = Path(__file__).with_name("database.db")
load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
VEHICLE_DATABASES_API_KEY = os.getenv("VEHICLE_DATABASES_API_KEY")


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db_connection()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            vin TEXT,
            year TEXT NOT NULL,
            make TEXT NOT NULL,
            model TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS estimates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            vehicle_id INTEGER NOT NULL,
            repair_description TEXT NOT NULL,
            labor_hours REAL NOT NULL,
            labor_rate REAL NOT NULL,
            extra_costs REAL NOT NULL,
            extra_cost_notes TEXT,
            tax_rate REAL NOT NULL,
            parts_total REAL NOT NULL,
            labor_total REAL NOT NULL,
            subtotal REAL NOT NULL,
            tax_amount REAL NOT NULL,
            total REAL NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE,
            FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            estimate_id INTEGER NOT NULL,
            part_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            part_cost REAL NOT NULL,
            line_total REAL NOT NULL,
            FOREIGN KEY (estimate_id) REFERENCES estimates(id) ON DELETE CASCADE
        );
        """
    )

    columns = conn.execute("PRAGMA table_info(vehicles)").fetchall()
    column_names = [column["name"] for column in columns]

    if "vin" not in column_names:
        conn.execute("ALTER TABLE vehicles ADD COLUMN vin TEXT")

    estimate_columns = conn.execute("PRAGMA table_info(estimates)").fetchall()
    estimate_column_names = [column["name"] for column in estimate_columns]

    if "updated_at" not in estimate_column_names:
        conn.execute("ALTER TABLE estimates ADD COLUMN updated_at TEXT")

    conn.commit()
    conn.close()


@app.context_processor
def utility_processor():
    def money(value):
        try:
            return "${:,.2f}".format(float(value))
        except (TypeError, ValueError):
            return "$0.00"

    return dict(money=money)


def call_gemini_text(prompt):
    if not GEMINI_API_KEY:
        return None

    try:
        client = genai.Client(api_key=GEMINI_API_KEY)

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt
        )

        return response.text.strip()

    except Exception as error:
        print("Gemini API error:", error)
        return None


def build_rule_based_review(estimate, parts):
    labor_rate = float(estimate["labor_rate"] or 0)
    labor_hours = float(estimate["labor_hours"] or 0)
    parts_total = float(estimate["parts_total"] or 0)
    extra_costs = float(estimate["extra_costs"] or 0)
    subtotal = float(estimate["subtotal"] or 0)
    tax_rate = float(estimate["tax_rate"] or 0)

    make = str(estimate["make"] or "").lower()
    model = str(estimate["model"] or "").lower()
    vehicle_name = f"{make} {model}"

    luxury_makes = ["bmw", "mercedes", "audi", "lexus", "porsche", "cadillac", "tesla", "infiniti", "acura", "jaguar", "land rover"]
    exotic_keywords = ["ferrari", "lamborghini", "mclaren", "bentley", "rolls", "lfa", "r8", "nsx"]
    performance_keywords = ["amg", "m3", "m4", "m5", "srt", "hellcat", "shelby", "gt500", "corvette", "zl1"]

    if any(word in vehicle_name for word in exotic_keywords):
        vehicle_category = "Exotic / High-End Vehicle"
        labor_low, labor_high = 150, 300
    elif make in luxury_makes or any(word in vehicle_name for word in performance_keywords):
        vehicle_category = "Luxury / Performance Vehicle"
        labor_low, labor_high = 100, 220
    else:
        vehicle_category = "Standard Vehicle"
        labor_low, labor_high = 65, 160

    warnings = []
    positives = []

    if labor_rate < labor_low:
        warnings.append("The labor rate is unusually low for this vehicle category. Make sure the estimate includes all needed labor.")
    elif labor_rate > labor_high:
        warnings.append("The labor rate is higher than the usual range for this vehicle category.")
    else:
        positives.append("The labor rate looks reasonable for this vehicle category.")

    if labor_hours > 40:
        warnings.append("Labor hours are high, so the repair should have a clear explanation.")
    elif labor_hours > 0:
        positives.append("Labor hours were included and calculated correctly.")

    if parts_total > 7000 and vehicle_category == "Standard Vehicle":
        warnings.append("The parts total is high for a standard vehicle. Compare OEM and aftermarket part prices.")
    elif parts_total > 12000:
        warnings.append("The parts total is very high. It may be normal for high-end vehicles, but it should be reviewed.")
    elif parts_total > 0:
        positives.append("The parts total does not look unusual from a basic review.")

    if subtotal > 0 and extra_costs > subtotal * 0.20:
        warnings.append("Extra costs are more than 20% of the subtotal. The notes should clearly explain them.")
    else:
        positives.append("Extra costs look reasonable compared to the subtotal.")

    if tax_rate < 0 or tax_rate > 10:
        warnings.append("The tax rate looks unusual. Double-check the percentage.")
    else:
        positives.append("The tax rate looks normal.")

    if len(warnings) == 0:
        level = "Low"
        summary = "This estimate looks reasonable based on the information entered."
    elif len(warnings) <= 2:
        level = "Medium"
        summary = "This estimate may need review before approval."
    else:
        level = "High"
        summary = "This estimate has multiple items that should be reviewed carefully."

    lines = [
        f"Review level: {level}",
        f"Vehicle category: {vehicle_category}",
        "",
        "What looks okay:"
    ]

    for item in positives:
        lines.append(f"- {item}")

    if warnings:
        lines.append("")
        lines.append("Items to review:")
        for item in warnings:
            lines.append(f"- {item}")

    lines.append("")
    lines.append(summary)
    lines.append("")
    lines.append("Note: This is not live OEM or dealer pricing. It is a project-based estimate review.")

    return "\n".join(lines)


def get_estimate_and_parts(estimate_id):
    conn = get_db_connection()

    estimate = conn.execute(
        """
        SELECT
            estimates.*,
            customers.name AS customer_name,
            customers.phone,
            vehicles.vin,
            vehicles.year,
            vehicles.make,
            vehicles.model
        FROM estimates
        JOIN customers ON estimates.customer_id = customers.id
        JOIN vehicles ON estimates.vehicle_id = vehicles.id
        WHERE estimates.id = ?
        """,
        (estimate_id,),
    ).fetchone()

    parts = conn.execute(
        "SELECT * FROM parts WHERE estimate_id = ? ORDER BY id",
        (estimate_id,),
    ).fetchall()

    conn.close()
    return estimate, parts

def make_rule_based_repair_description(raw_description):
    text = raw_description.replace("\n", ",").replace(";", ",")
    items = [item.strip().strip(".") for item in text.split(",") if item.strip()]

    if not items:
        return raw_description

    sentences = []

    for item in items:
        words = item.split()

        if len(words) > 1 and words[-1].lower() in ["replace", "repair", "repaint", "refinish", "install"]:
            action = words[-1].capitalize()
            target = " ".join(words[:-1])
            sentence = f"{action} {target}."
        else:
            sentence = item[0].upper() + item[1:]
            if not sentence.endswith("."):
                sentence += "."

        sentences.append(sentence)

        verification_sentence = "Verify fitment, alignment, and proper operation after repairs are completed."

    if verification_sentence.lower() not in raw_description.lower():
        sentences.append(verification_sentence)

    return " ".join(sentences)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/decode-vin")
def decode_vin():
    vin = request.args.get("vin", "").strip().upper()

    if not vin:
        return jsonify({"success": False, "message": "Please enter a VIN."})

    if len(vin) != 17:
        return jsonify({"success": False, "message": "VIN must be 17 characters long."})

    try:
        encoded_vin = urllib.parse.quote(vin)
        api_url = f"https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{encoded_vin}?format=json"

        with urllib.request.urlopen(api_url, timeout=10) as response:
            data = json.loads(response.read().decode())

        results = data.get("Results", [])

        if not results:
            return jsonify({"success": False, "message": "No vehicle information found."})

        vehicle = results[0]

        year = vehicle.get("ModelYear", "")
        make = vehicle.get("Make", "")
        model = vehicle.get("Model", "")

        if not year and not make and not model:
            return jsonify({"success": False, "message": "VIN could not be decoded."})

        return jsonify({
            "success": True,
            "year": year,
            "make": make,
            "model": model,
            "trim": vehicle.get("Trim", ""),
            "body_class": vehicle.get("BodyClass", ""),
            "engine": vehicle.get("EngineModel", "")
        })

    except Exception:
        return jsonify({
            "success": False,
            "message": "Could not connect to the VIN decoder. Check your internet connection."
        })
    
    
def make_rule_based_estimate_suggestion(description, vehicle_make, vehicle_model):
    text = description.lower()
    make = vehicle_make.lower()
    model = vehicle_model.lower()

    parts = []

    if "headlight" in text or "light" in text:
        parts.append({"part_name": "Headlight Assembly", "quantity": 1, "part_cost": 450})

    if "fender" in text:
        parts.append({"part_name": "Fender", "quantity": 1, "part_cost": 350})

    if "bumper" in text:
        parts.append({"part_name": "Front Bumper Cover", "quantity": 1, "part_cost": 500})

    if "hood" in text:
        parts.append({"part_name": "Hood Panel", "quantity": 1, "part_cost": 650})

    if "grille" in text or "grill" in text:
        parts.append({"part_name": "Front Grille", "quantity": 1, "part_cost": 275})

    if "mirror" in text:
        parts.append({"part_name": "Side Mirror Assembly", "quantity": 1, "part_cost": 250})

    if "door" in text:
        parts.append({"part_name": "Door Shell", "quantity": 1, "part_cost": 700})

    if "exhaust" in text:
        parts.append({"part_name": "Exhaust System", "quantity": 1, "part_cost": 1800})

    if "supercharger" in text:
        parts.append({"part_name": "Supercharger Kit", "quantity": 1, "part_cost": 6500})

    if "intake" in text:
        parts.append({"part_name": "Air Intake System", "quantity": 1, "part_cost": 450})

    if "tune" in text or "tuning" in text or "program" in text:
        parts.append({"part_name": "Performance Tuning Service", "quantity": 1, "part_cost": 700})

    if not parts:
        parts.append({"part_name": "Repair Materials", "quantity": 1, "part_cost": 150})

    luxury_makes = ["bmw", "mercedes", "audi", "lexus", "cadillac", "porsche", "tesla", "land rover"]
    truck_words = ["f150", "f-150", "silverado", "ram", "sierra", "tundra", "tacoma"]

    if make in luxury_makes:
        labor_rate = 125
    elif any(word in model for word in truck_words):
        labor_rate = 110
    else:
        labor_rate = 90

    labor_hours = 2.0

    if "replace" in text:
        labor_hours += 1.5

    if "exhaust" in text:
        labor_hours += 3.0

    if "supercharger" in text:
        labor_hours += 8.0

    if "upgrade" in text or "upgraded" in text:
        labor_hours += 2.0

    if "paint" in text or "repaint" in text or "refinish" in text:
        labor_hours += 3.0

    if "repair" in text:
        labor_hours += 2.0

    if len(parts) >= 3:
        labor_hours += 2.0

    extra_costs = 0
    extra_cost_notes = ""

    if "paint" in text or "repaint" in text or "refinish" in text:
        extra_costs = 175
        extra_cost_notes = "Paint materials and shop supplies."

    if "supercharger" in text or "exhaust" in text:
        extra_costs = max(extra_costs, 250)
        extra_cost_notes = "Performance installation supplies, hardware, and shop materials."

    return {
        "parts": parts,
        "labor_hours": round(labor_hours, 1),
        "labor_rate": labor_rate,
        "tax_rate": 6,
        "extra_costs": extra_costs,
        "extra_cost_notes": extra_cost_notes
    }


def clean_ai_estimate_suggestion(data):
    cleaned_parts = []

    for part in data.get("parts", [])[:8]:
        part_name = str(part.get("part_name", "")).strip()

        if not part_name:
            continue

        try:
            quantity = int(part.get("quantity", 1))
        except (TypeError, ValueError):
            quantity = 1

        try:
            part_cost = float(part.get("part_cost", 0))
        except (TypeError, ValueError):
            part_cost = 0

        if quantity < 1:
            quantity = 1

        if part_cost < 0:
            part_cost = 0

        cleaned_parts.append({
            "part_name": part_name,
            "quantity": quantity,
            "part_cost": round(part_cost, 2)
        })

    if not cleaned_parts:
        cleaned_parts.append({
            "part_name": "Repair Materials",
            "quantity": 1,
            "part_cost": 0
        })

    def clean_number(value, default):
        try:
            value = float(value)
            if value < 0:
                return default
            return round(value, 2)
        except (TypeError, ValueError):
            return default

    return {
        "parts": cleaned_parts,
        "labor_hours": clean_number(data.get("labor_hours"), 2),
        "labor_rate": clean_number(data.get("labor_rate"), 90),
        "tax_rate": clean_number(data.get("tax_rate"), 6),
        "extra_costs": clean_number(data.get("extra_costs"), 0),
        "extra_cost_notes": str(data.get("extra_cost_notes", "")).strip()
    }


def fetch_vehicle_database_repairs(vin):
    api_key = os.getenv("VEHICLE_DATABASES_API_KEY")

    if not api_key or not vin or len(vin) != 17:
        return None

    api_url = f"https://api.vehicledatabases.com/repair-estimates/{vin}"

    try:
        request_obj = urllib.request.Request(
            api_url,
            headers={
                "x-authkey": api_key,
                "User-Agent": "Mozilla/5.0",
                "Accept": "application/json"
            }
        )

        with urllib.request.urlopen(request_obj, timeout=15) as response:
            data = json.loads(response.read().decode())

        if data.get("status") != "success":
            return None

        return data

    except Exception as error:
        print("Vehicle Databases API error:", error)
        return None


def clean_service_name(name):
    name = str(name or "").strip()

    prefixes = [
        "Change - ",
        "Replace - ",
        "Inspect - ",
        "Flush/replace - ",
        "Rotate/adjust air pressure - ",
        "Inspect/adjust - "
    ]

    for prefix in prefixes:
        if name.startswith(prefix):
            name = name.replace(prefix, "", 1)

    return name.strip()


def normalize_repair_tokens(text):
    text = str(text or "").lower()

    replacements = {
        "&": " ",
        "/": " ",
        "-": " ",
        ",": " ",
        ".": " ",
        "brakes": "brake",
        "tires": "tire",
        "wheels": "wheel",
        "plugs": "plug",
        "filters": "filter",
        "belts": "belt",
        "fluids": "fluid",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    ignore_words = {
        "the", "and", "with", "for", "from", "need", "needs", "new",
        "repair", "replace", "change", "inspect", "flush", "adjust",
        "service", "system", "vehicle", "car"
    }

    tokens = []

    for word in text.split():
        word = word.strip()
        if len(word) <= 2:
            continue
        if word in ignore_words:
            continue
        tokens.append(word)

    return tokens


def score_repair_match(service_name, description):
    service_tokens = normalize_repair_tokens(clean_service_name(service_name))
    description_tokens = normalize_repair_tokens(description)

    if not service_tokens or not description_tokens:
        return 0

    score = 0

    for token in service_tokens:
        if token in description_tokens:
            score += 2
        else:
            for desc_token in description_tokens:
                if token in desc_token or desc_token in token:
                    score += 1
                    break

    return score


def match_vehicle_database_repair(api_data, description):
    if not api_data:
        return None

    repair_data = api_data.get("data", {}).get("data", [])

    best_match = None
    best_score = 0

    for mileage_block in repair_data:
        mileage = mileage_block.get("mileage", "")

        for item in mileage_block.get("items", []):
            matched_parts = []
            matched_labor = []
            score = 0

            for part in item.get("parts", []):
                part_score = score_repair_match(part.get("type", ""), description)

                if part_score > 0:
                    score += part_score
                    matched_parts.append(part)

            for labor in item.get("labor", []):
                labor_score = score_repair_match(labor.get("type", ""), description)

                if labor_score > 0:
                    score += labor_score
                    matched_labor.append(labor)

            if score > best_score:
                best_score = score
                best_match = {
                    "mileage": mileage,
                    "parts": matched_parts,
                    "labor": matched_labor
                }

    if not best_match or best_score == 0:
        return None

    parts = []

    for part in best_match["parts"]:
        parts.append({
            "part_name": clean_service_name(part.get("type", "Repair Part")),
            "quantity": 1,
            "part_cost": round(float(part.get("total_cost", 0) or 0), 2)
        })

    if not parts:
        parts.append({
            "part_name": "No Parts Required / Inspection Service",
            "quantity": 1,
            "part_cost": 0
        })

    total_labor_hours = 0
    labor_rates = []

    for labor in best_match["labor"]:
        total_labor_hours += float(labor.get("time_required_hours", 0) or 0)

        hourly_rate = float(labor.get("hourly_rate", 0) or 0)
        if hourly_rate > 0:
            labor_rates.append(hourly_rate)

    if labor_rates:
        labor_rate = sum(labor_rates) / len(labor_rates)
    else:
        labor_rate = 55

    if total_labor_hours <= 0:
        total_labor_hours = 0.5

    return {
        "parts": parts,
        "labor_hours": round(total_labor_hours, 2),
        "labor_rate": round(labor_rate, 2),
        "tax_rate": 6,
        "extra_costs": 0,
        "extra_cost_notes": (
            "Real maintenance/repair estimate data matched from Vehicle Databases API "
            f"at the {best_match['mileage']}-mile service interval."
        )
    }


@app.route("/api/generate-estimate-fields", methods=["POST"])
def generate_estimate_fields():
    data = request.get_json(silent=True) or {}

    vin = data.get("vin", "").strip().upper()
    vehicle_year = data.get("vehicle_year", "").strip()
    vehicle_make = data.get("vehicle_make", "").strip()
    vehicle_model = data.get("vehicle_model", "").strip()
    description = data.get("description", "").strip()

    if not description:
        return jsonify({
            "success": False,
            "message": "Enter a repair description first."
        })

    fallback = make_rule_based_estimate_suggestion(
        description,
        vehicle_make,
        vehicle_model
    )

    vehicle_db_data = fetch_vehicle_database_repairs(vin)
    vehicle_db_suggestion = match_vehicle_database_repair(vehicle_db_data, description)

    if vehicle_db_suggestion:
        return jsonify({
            "success": True,
            "source": "Vehicle Databases API",
            "message": "Estimate fields generated using real Vehicle Databases repair estimate data.",
            "suggestion": vehicle_db_suggestion
        })

    if not GEMINI_API_KEY:
        return jsonify({
            "success": True,
            "source": "Rule-based fallback",
            "message": "Gemini API key was not found, so the built-in estimate helper was used.",
            "suggestion": fallback
        })

    try:
        prompt = f"""
You are helping an auto repair shop create a rough repair estimate.

Vehicle:
VIN: {vin or "Not provided"}
Year: {vehicle_year or "Not provided"}
Make: {vehicle_make or "Not provided"}
Model: {vehicle_model or "Not provided"}

Repair description:
{description}

Generate a rough estimate suggestion.

Return ONLY valid JSON using this exact structure:
{{
  "parts": [
    {{
      "part_name": "string",
      "quantity": 1,
      "part_cost": 0
    }}
  ],
  "labor_hours": 0,
  "labor_rate": 0,
  "tax_rate": 6,
  "extra_costs": 0,
  "extra_cost_notes": "string"
}}

Rules:
- Do not include markdown.
- Do not include explanations outside the JSON.
- Do not invent unrelated damage.
- Use clear auto body repair part names.
- Include estimated part costs because the form needs them.
- Keep parts list between 1 and 8 parts.
- Use Michigan tax rate of 6 unless another tax rate is clearly needed.
- Extra costs should only be used for paint materials, shop supplies, hazardous disposal, or similar notes.
- This is a rough estimate, not guaranteed OEM pricing.
"""

        raw_text = call_gemini_text(prompt)

        if not raw_text:
            raise ValueError("No text returned from Gemini.")

        start = raw_text.find("{")
        end = raw_text.rfind("}")

        if start == -1 or end == -1:
            raise ValueError("No JSON found in AI response.")

        json_text = raw_text[start:end + 1]
        ai_data = json.loads(json_text)

        suggestion = clean_ai_estimate_suggestion(ai_data)

        return jsonify({
            "success": True,
            "source": "Gemini API",
            "message": "Estimate fields generated using Gemini API.",
            "suggestion": suggestion
        })

    except Exception as error:
        print("Gemini generate-estimate-fields error:", error)

    return jsonify({
        "success": True,
        "source": "Rule-based fallback",
        "message": "Gemini API was unavailable, so the built-in estimate helper was used.",
        "suggestion": fallback
    })


@app.route("/api/improve-description", methods=["POST"])
def improve_description():
    data = request.get_json(silent=True) or {}

    raw_description = data.get("description", "").strip()
    vehicle_year = data.get("vehicle_year", "").strip()
    vehicle_make = data.get("vehicle_make", "").strip()
    vehicle_model = data.get("vehicle_model", "").strip()
    vin = data.get("vin", "").strip().upper()

    if not raw_description:
        return jsonify({
            "success": False,
            "message": "Enter a repair description first."
        })

    fallback_description = make_rule_based_repair_description(raw_description)

    if not GEMINI_API_KEY:
        return jsonify({
            "success": True,
            "source": "Rule-based fallback",
            "description": fallback_description,
            "message": "Gemini API key was not found, so the built-in helper was used."
        })

    try:
        prompt = f"""
Vehicle:
VIN: {vin or "Not provided"}
Year: {vehicle_year or "Not provided"}
Make: {vehicle_make or "Not provided"}
Model: {vehicle_model or "Not provided"}

Rough repair notes:
{raw_description}

Rewrite the rough repair notes into a professional auto repair estimate description.

Rules:
- Do not invent new damage.
- Do not add prices.
- Do not add labor hours.
- Keep it short and professional.
- Write 2 to 5 clear sentences.
- Use repair shop wording.
"""

        raw_text = call_gemini_text(prompt)

        if not raw_text:
            raise ValueError("No text returned from Gemini.")

        improved_description = raw_text.strip()

        if not improved_description:
            improved_description = fallback_description

        return jsonify({
            "success": True,
            "source": "Gemini API",
            "description": improved_description,
            "message": "Description improved using Gemini API."
        })

    except Exception as error:
        print("Gemini improve-description error:", error)

    return jsonify({
        "success": True,
        "source": "Rule-based fallback",
        "description": fallback_description,
        "message": "Gemini API was unavailable, so the built-in helper was used."
    })

@app.route("/create", methods=["GET", "POST"])
def create_estimate():
    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip()
        phone = request.form.get("phone", "").strip()
        vin = request.form.get("vin", "").strip().upper()
        vehicle_year = request.form.get("vehicle_year", "").strip()
        vehicle_make = request.form.get("vehicle_make", "").strip()
        vehicle_model = request.form.get("vehicle_model", "").strip()
        repair_description = request.form.get("repair_description", "").strip()
        extra_cost_notes = request.form.get("extra_cost_notes", "").strip()

        try:
            labor_hours = float(request.form.get("labor_hours", 0) or 0)
            labor_rate = float(request.form.get("labor_rate", 0) or 0)
            extra_costs = float(request.form.get("extra_costs", 0) or 0)
            tax_rate_percent = float(request.form.get("tax_rate", 0) or 0)
        except ValueError:
            flash("Please enter valid numbers for labor, extra costs, and tax rate.", "error")
            return redirect(url_for("create_estimate"))

        part_names = request.form.getlist("part_name[]")
        quantities = request.form.getlist("quantity[]")
        part_costs = request.form.getlist("part_cost[]")

        parts = []
        parts_total = 0.0

        for name, qty, cost in zip(part_names, quantities, part_costs):
            name = name.strip()
            if not name:
                continue

            try:
                quantity = int(qty or 0)
                part_cost = float(cost or 0)
            except ValueError:
                flash("Please enter valid numbers for part quantity and cost.", "error")
                return redirect(url_for("create_estimate"))

            if quantity <= 0 or part_cost < 0:
                flash("Part quantity must be greater than 0 and cost cannot be negative.", "error")
                return redirect(url_for("create_estimate"))

            line_total = quantity * part_cost
            parts_total += line_total
            parts.append((name, quantity, part_cost, line_total))

        if not customer_name or not phone or not vehicle_year or not vehicle_make or not vehicle_model or not repair_description:
            flash("Please fill out all required customer, vehicle, and repair fields.", "error")
            return redirect(url_for("create_estimate"))

        labor_total = labor_hours * labor_rate
        subtotal = parts_total + labor_total + extra_costs
        tax_rate_decimal = tax_rate_percent / 100
        tax_amount = subtotal * tax_rate_decimal
        total = subtotal + tax_amount
        created_at = datetime.now().strftime("%Y-%m-%d %I:%M %p")

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            "INSERT INTO customers (name, phone) VALUES (?, ?)",
            (customer_name, phone),
        )
        customer_id = cursor.lastrowid

        cursor.execute(
            "INSERT INTO vehicles (customer_id, vin, year, make, model) VALUES (?, ?, ?, ?, ?)",
            (customer_id, vin, vehicle_year, vehicle_make, vehicle_model),
        )
        vehicle_id = cursor.lastrowid

        cursor.execute(
            """
            INSERT INTO estimates (
                customer_id, vehicle_id, repair_description,
                labor_hours, labor_rate, extra_costs, extra_cost_notes,
                tax_rate, parts_total, labor_total, subtotal, tax_amount, total, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id,
                vehicle_id,
                repair_description,
                labor_hours,
                labor_rate,
                extra_costs,
                extra_cost_notes,
                tax_rate_percent,
                parts_total,
                labor_total,
                subtotal,
                tax_amount,
                total,
                created_at,
            ),
        )
        estimate_id = cursor.lastrowid

        for part in parts:
            cursor.execute(
                """
                INSERT INTO parts (estimate_id, part_name, quantity, part_cost, line_total)
                VALUES (?, ?, ?, ?, ?)
                """,
                (estimate_id, part[0], part[1], part[2], part[3]),
            )

        conn.commit()
        conn.close()

        flash("Estimate created successfully.", "success")
        return redirect(url_for("view_estimate", estimate_id=estimate_id))

    return render_template("create_estimate.html")


@app.route("/estimates")
def estimates():
    conn = get_db_connection()
    rows = conn.execute(
        """
        SELECT
            estimates.id,
            estimates.created_at,
            estimates.total,
            customers.name AS customer_name,
            vehicles.vin,
            vehicles.year,
            vehicles.make,
            vehicles.model
        FROM estimates
        JOIN customers ON estimates.customer_id = customers.id
        JOIN vehicles ON estimates.vehicle_id = vehicles.id
        ORDER BY estimates.id DESC
        """
    ).fetchall()
    conn.close()
    return render_template("estimates.html", estimates=rows)


@app.route("/estimate/<int:estimate_id>")
def view_estimate(estimate_id):
    conn = get_db_connection()
    estimate = conn.execute(
        """
        SELECT
            estimates.*,
            customers.name AS customer_name,
            customers.phone,
            vehicles.vin,
            vehicles.year,
            vehicles.make,
            vehicles.model
        FROM estimates
        JOIN customers ON estimates.customer_id = customers.id
        JOIN vehicles ON estimates.vehicle_id = vehicles.id
        WHERE estimates.id = ?
        """,
        (estimate_id,),
    ).fetchone()

    parts = conn.execute(
        "SELECT * FROM parts WHERE estimate_id = ? ORDER BY id",
        (estimate_id,),
    ).fetchall()
    conn.close()

    if estimate is None:
        flash("Estimate not found.", "error")
        return redirect(url_for("estimates"))

    return render_template("view_estimate.html", estimate=estimate, parts=parts)


@app.route("/estimate/<int:estimate_id>/edit", methods=["GET", "POST"])
def edit_estimate(estimate_id):
    conn = get_db_connection()

    estimate = conn.execute(
        """
        SELECT
            estimates.*,
            customers.name AS customer_name,
            customers.phone,
            vehicles.vin,
            vehicles.year,
            vehicles.make,
            vehicles.model
        FROM estimates
        JOIN customers ON estimates.customer_id = customers.id
        JOIN vehicles ON estimates.vehicle_id = vehicles.id
        WHERE estimates.id = ?
        """,
        (estimate_id,),
    ).fetchone()

    if estimate is None:
        conn.close()
        flash("Estimate not found.", "error")
        return redirect(url_for("estimates"))

    parts_from_db = conn.execute(
        "SELECT * FROM parts WHERE estimate_id = ? ORDER BY id",
        (estimate_id,),
    ).fetchall()

    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip()
        phone = request.form.get("phone", "").strip()
        vin = request.form.get("vin", "").strip().upper()
        vehicle_year = request.form.get("vehicle_year", "").strip()
        vehicle_make = request.form.get("vehicle_make", "").strip()
        vehicle_model = request.form.get("vehicle_model", "").strip()
        repair_description = request.form.get("repair_description", "").strip()
        extra_cost_notes = request.form.get("extra_cost_notes", "").strip()

        try:
            labor_hours = float(request.form.get("labor_hours", 0) or 0)
            labor_rate = float(request.form.get("labor_rate", 0) or 0)
            extra_costs = float(request.form.get("extra_costs", 0) or 0)
            tax_rate_percent = float(request.form.get("tax_rate", 0) or 0)
        except ValueError:
            conn.close()
            flash("Please enter valid numbers for labor, extra costs, and tax rate.", "error")
            return redirect(url_for("edit_estimate", estimate_id=estimate_id))

        part_names = request.form.getlist("part_name[]")
        quantities = request.form.getlist("quantity[]")
        part_costs = request.form.getlist("part_cost[]")

        updated_parts = []
        parts_total = 0.0

        for name, qty, cost in zip(part_names, quantities, part_costs):
            name = name.strip()

            if not name:
                continue

            try:
                quantity = int(qty or 0)
                part_cost = float(cost or 0)
            except ValueError:
                conn.close()
                flash("Please enter valid numbers for part quantity and cost.", "error")
                return redirect(url_for("edit_estimate", estimate_id=estimate_id))

            if quantity <= 0 or part_cost < 0:
                conn.close()
                flash("Part quantity must be greater than 0 and cost cannot be negative.", "error")
                return redirect(url_for("edit_estimate", estimate_id=estimate_id))

            line_total = quantity * part_cost
            parts_total += line_total
            updated_parts.append((name, quantity, part_cost, line_total))

        if not customer_name or not phone or not vehicle_year or not vehicle_make or not vehicle_model or not repair_description:
            conn.close()
            flash("Please fill out all required customer, vehicle, and repair fields.", "error")
            return redirect(url_for("edit_estimate", estimate_id=estimate_id))

        labor_total = labor_hours * labor_rate
        subtotal = parts_total + labor_total + extra_costs
        tax_rate_decimal = tax_rate_percent / 100
        tax_amount = subtotal * tax_rate_decimal
        total = subtotal + tax_amount
        updated_at = datetime.now().strftime("%Y-%m-%d %I:%M %p")

        cursor = conn.cursor()

        cursor.execute(
            "UPDATE customers SET name = ?, phone = ? WHERE id = ?",
            (customer_name, phone, estimate["customer_id"]),
        )

        cursor.execute(
            "UPDATE vehicles SET vin = ?, year = ?, make = ?, model = ? WHERE id = ?",
            (vin, vehicle_year, vehicle_make, vehicle_model, estimate["vehicle_id"]),
        )

        cursor.execute(
            """
            UPDATE estimates
            SET repair_description = ?,
                labor_hours = ?,
                labor_rate = ?,
                extra_costs = ?,
                extra_cost_notes = ?,
                tax_rate = ?,
                parts_total = ?,
                labor_total = ?,
                subtotal = ?,
                tax_amount = ?,
                total = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                repair_description,
                labor_hours,
                labor_rate,
                extra_costs,
                extra_cost_notes,
                tax_rate_percent,
                parts_total,
                labor_total,
                subtotal,
                tax_amount,
                total,
                updated_at,
                estimate_id,
            ),
        )

        cursor.execute("DELETE FROM parts WHERE estimate_id = ?", (estimate_id,))

        for part in updated_parts:
            cursor.execute(
                """
                INSERT INTO parts (estimate_id, part_name, quantity, part_cost, line_total)
                VALUES (?, ?, ?, ?, ?)
                """,
                (estimate_id, part[0], part[1], part[2], part[3]),
            )

        conn.commit()
        conn.close()

        flash("Estimate updated successfully.", "success")
        return redirect(url_for("view_estimate", estimate_id=estimate_id))

    conn.close()
    return render_template("edit_estimate.html", estimate=estimate, parts=parts_from_db)


@app.route("/api/ai-review/<int:estimate_id>")
def ai_review(estimate_id):
    estimate, parts = get_estimate_and_parts(estimate_id)

    if estimate is None:
        return jsonify({
            "success": False,
            "message": "Estimate not found."
        }), 404

    parts_list = [
        {
            "part_name": part["part_name"],
            "quantity": part["quantity"],
            "part_cost": part["part_cost"],
            "line_total": part["line_total"]
        }
        for part in parts
    ]

    estimate_data = {
        "estimate_id": estimate["id"],
        "customer_name": estimate["customer_name"],
        "phone": estimate["phone"],
        "vin": estimate["vin"],
        "vehicle": f'{estimate["year"]} {estimate["make"]} {estimate["model"]}',
        "repair_description": estimate["repair_description"],
        "parts": parts_list,
        "parts_total": estimate["parts_total"],
        "labor_hours": estimate["labor_hours"],
        "labor_rate": estimate["labor_rate"],
        "labor_total": estimate["labor_total"],
        "extra_costs": estimate["extra_costs"],
        "extra_cost_notes": estimate["extra_cost_notes"],
        "tax_rate": estimate["tax_rate"],
        "subtotal": estimate["subtotal"],
        "tax_amount": estimate["tax_amount"],
        "total": estimate["total"]
    }

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        return jsonify({
            "success": True,
            "source": "Rule-based fallback",
            "review": build_rule_based_review(estimate, parts)
        })

    try:
        prompt = f"""
You are an automotive estimate review assistant for a student Flask repair-estimate project.

Review this estimate for reasonableness. Do not claim exact OEM/dealer pricing and do not say the customer is definitely getting ripped off. Give a practical review based on the vehicle type, labor rate, labor hours, parts total, extra costs, tax, and final total.

Return a short structured review with these sections:
1. Overall review level: Low, Medium, or High
2. What looks reasonable
3. What may need review
4. Recommendation

Estimate data:
{json.dumps(estimate_data, indent=2)}
"""

        review_text = call_gemini_text(prompt)

        if not review_text:
            raise ValueError("No review text returned from Gemini.")

        return jsonify({
            "success": True,
            "source": "Gemini API",
            "review": review_text
        })

    except Exception as error:
        return jsonify({
            "success": True,
            "source": "Rule-based fallback",
            "review": build_rule_based_review(estimate, parts),
            "message": "Gemini API was unavailable, so the built-in review assistant was used instead."
        })


@app.route("/estimate/<int:estimate_id>/delete", methods=["POST"])
def delete_estimate(estimate_id):
    conn = get_db_connection()
    estimate = conn.execute(
        "SELECT customer_id FROM estimates WHERE id = ?",
        (estimate_id,),
    ).fetchone()

    if estimate is None:
        conn.close()
        flash("Estimate not found.", "error")
        return redirect(url_for("estimates"))

    conn.execute("DELETE FROM customers WHERE id = ?", (estimate["customer_id"],))
    conn.commit()
    conn.close()

    flash("Estimate deleted successfully.", "success")
    return redirect(url_for("estimates"))


if __name__ == "__main__":
    init_db()
    app.run(debug=True)