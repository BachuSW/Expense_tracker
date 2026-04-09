from flask import Flask, request, jsonify
from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError
from bson import ObjectId
from dotenv import load_dotenv
import os
from datetime import datetime, date, timedelta

load_dotenv()

app = Flask(__name__)

# ─────────────────────────────────────────────
# MongoDB Connection
# ─────────────────────────────────────────────
MONGO_URI = os.getenv("MONGO_URI", "mongodb+srv://bachuw66_db_user:9zidMIXEqQUJWGyG@cluster0.tedf7mw.mongodb.net/?appName=Cluster0")
DB_NAME   = os.getenv("MONGO_DB",  "expense_tracker")

if not MONGO_URI:
    print("❌ MONGO_URI environment variable not set")
    sys.exit(1)

try:
    client = MongoClient(
        MONGO_URI,
        serverSelectionTimeoutMS=20000,
        tls=True,
        tlsAllowInvalidCertificates=True,
        tlsAllowInvalidHostnames=True,
        retryWrites=True
    )
    # Test the connection
    client.admin.command('ping')
    db = client[DB_NAME]
    collection = db["expenses"]
    print("✅ Connected to MongoDB Atlas")
except Exception as e:
    print(f"❌ MongoDB connection failed: {e}")
    print("   Check MONGO_URI and network access (allow 0.0.0.0/0 in Atlas)")
    sys.exit(1)

# ─────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────
CATEGORIES = [
    "Food & Dining", "Transport", "Shopping", "Entertainment",
    "Health", "Housing", "Education", "Travel", "Utilities", "Other"
]

CATEGORY_ICONS = {
    "Food & Dining": "🍜", "Transport": "🚌", "Shopping": "🛍️",
    "Entertainment": "🎬", "Health": "💊", "Housing": "🏠",
    "Education": "📚", "Travel": "✈️", "Utilities": "⚡", "Other": "📌"
}

# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def serialize(doc):
    """Convert a MongoDB document to a JSON-safe dict."""
    doc["id"] = str(doc.pop("_id"))
    doc.pop("created_at", None)
    return doc

def build_date_filter(period: str) -> dict:
    """Return a MongoDB $match query for the requested time period."""
    today = date.today()
    if period == "today":
        return {"date": today.isoformat()}
    elif period == "week":
        start = (today - timedelta(days=7)).isoformat()
        return {"date": {"$gte": start, "$lte": today.isoformat()}}
    elif period == "month":
        start = today.replace(day=1).isoformat()
        return {"date": {"$gte": start, "$lte": today.isoformat()}}
    elif period == "year":
        start = today.replace(month=1, day=1).isoformat()
        return {"date": {"$gte": start, "$lte": today.isoformat()}}
    return {}   # "all" — no date restriction

# ─────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────
@app.route("/")
def index():
    """Serve the main HTML file."""
    path = os.path.join(os.path.dirname(__file__), "static", "index.html")
    if not os.path.exists(path):
        return jsonify({"error": "index.html not found in static folder"}), 404
    with open(path, encoding="utf-8") as f:
        return f.read()

# ── List expenses with filtering & sorting ──────────────────────────────────
@app.route("/api/expenses", methods=["GET"])
def get_expenses():
    period   = request.args.get("period",   "all")
    category = request.args.get("category", "all")
    sort_by  = request.args.get("sort",     "date_desc")

    query = build_date_filter(period)
    if category != "all":
        query["category"] = category

    sort_map = {
        "date_desc":   [("date", DESCENDING),   ("_id", DESCENDING)],
        "date_asc":    [("date", ASCENDING),    ("_id", ASCENDING)],
        "amount_desc": [("amount", DESCENDING)],
        "amount_asc":  [("amount", ASCENDING)],
    }
    sort_spec = sort_map.get(sort_by, sort_map["date_desc"])

    docs = list(collection.find(query).sort(sort_spec))
    return jsonify([serialize(d) for d in docs])

# ── Insert a new expense ─────────────────────────────────────────────────────
@app.route("/api/expenses", methods=["POST"])
def add_expense():
    data = request.json
    if not data:
        return jsonify({"error": "No data provided"}), 400
    
    required_fields = ["description", "amount", "category"]
    for field in required_fields:
        if field not in data:
            return jsonify({"error": f"Missing required field: {field}"}), 400
    
    try:
        doc = {
            "description": data["description"],
            "amount":      float(data["amount"]),
            "category":    data["category"],
            "date":        data.get("date", date.today().isoformat()),
            "note":        data.get("note", ""),
            "created_at":  datetime.utcnow()
        }
        result = collection.insert_one(doc)
        doc["id"] = str(result.inserted_id)
        doc.pop("_id", None)
        doc.pop("created_at", None)
        return jsonify(doc), 201
    except ValueError:
        return jsonify({"error": "Invalid amount value"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── Delete an expense by ObjectId ────────────────────────────────────────────
@app.route("/api/expenses/<expense_id>", methods=["DELETE"])
def delete_expense(expense_id):
    try:
        res = collection.delete_one({"_id": ObjectId(expense_id)})
        if res.deleted_count == 0:
            return jsonify({"error": "Not found"}), 404
        return jsonify({"success": True})
    except Exception:
        return jsonify({"error": "Invalid ID format"}), 400

# ── Dashboard summary — 
@app.route("/api/summary", methods=["GET"])
def get_summary():
    period = request.args.get("period", "month")
    today  = date.today()

    period_query = build_date_filter(period)
    trend_start  = (today - timedelta(days=29)).isoformat()
    trend_query  = {"date": {"$gte": trend_start, "$lte": today.isoformat()}}

    # Pipeline 1: totals + category breakdown for the selected period
    cat_results = list(collection.aggregate([
        {"$match": period_query},
        {"$group": {
            "_id":   "$category",
            "total": {"$sum": "$amount"},
            "count": {"$sum": 1}
        }},
        {"$sort": {"total": -1}}
    ]))

    total_amount = sum(r["total"] for r in cat_results)
    total_count  = sum(r["count"] for r in cat_results)
    by_category  = {r["_id"]: round(r["total"], 2) for r in cat_results}

    # Pipeline 2: daily spending for the 30-day trend chart (always fixed window)
    trend_results = list(collection.aggregate([
        {"$match": trend_query},
        {"$group": {
            "_id":   "$date",
            "total": {"$sum": "$amount"}
        }},
        {"$sort": {"_id": 1}}
    ]))
    daily_trend = {r["_id"]: round(r["total"], 2) for r in trend_results}

    return jsonify({
        "total":       round(total_amount, 2),
        "count":       total_count,
        "by_category": by_category,
        "daily_trend": daily_trend,
        "icons":       CATEGORY_ICONS
    })

# ── Categories list ──────────────────────────────────────────────────────────
@app.route("/api/categories", methods=["GET"])
def get_categories():
    return jsonify({"categories": CATEGORIES, "icons": CATEGORY_ICONS})

# ── Health / connection check ────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
def health():
    try:
        client.admin.command("ping")
        count = collection.count_documents({})
        return jsonify({"status": "ok", "db": DB_NAME, "total_expenses": count})
    except Exception as e:
        return jsonify({"status": "error", "detail": str(e)}), 500

# ─────────────────────────────────────────────
# Seed sample data (runs only on empty collection)
# ─────────────────────────────────────────────
def seed_sample_data():
    if collection.count_documents({}) > 0:
        return
    today = date.today()
    sample = [
        {"description": "Pad Thai lunch",      "amount": 85,   "category": "Food & Dining", "date": today.isoformat(),               "note": ""},
        {"description": "BTS SkyTrain",         "amount": 44,   "category": "Transport",     "date": today.isoformat(),               "note": ""},
        {"description": "Gym membership",       "amount": 800,  "category": "Health",        "date": today.replace(day=1).isoformat(), "note": "Monthly"},
        {"description": "Netflix subscription", "amount": 279,  "category": "Entertainment", "date": today.replace(day=2).isoformat(), "note": ""},
        {"description": "Electricity bill",     "amount": 1200, "category": "Utilities",     "date": today.replace(day=3).isoformat(), "note": ""},
        {"description": "Grocery shopping",     "amount": 650,  "category": "Shopping",      "date": today.replace(day=4).isoformat(), "note": "Tops Market"},
        {"description": "Coffee & pastry",      "amount": 165,  "category": "Food & Dining", "date": (today - timedelta(days=1)).isoformat(), "note": "Cafe Amazon"},
        {"description": "Grab taxi",            "amount": 120,  "category": "Transport",     "date": (today - timedelta(days=2)).isoformat(), "note": ""},
        {"description": "Movie tickets",        "amount": 380,  "category": "Entertainment", "date": (today - timedelta(days=3)).isoformat(), "note": "IMAX"},
        {"description": "Books",                "amount": 450,  "category": "Education",     "date": (today - timedelta(days=5)).isoformat(), "note": "Kinokuniya"},
    ]
    for doc in sample:
        doc["created_at"] = datetime.utcnow()
    collection.insert_many(sample)
    print(f"🌱 Seeded {len(sample)} sample expenses into MongoDB '{DB_NAME}'.")

if __name__ == "__main__":
    seed_sample_data()
    app.run(host="0.0.0.0", port=7860, debug=False)
