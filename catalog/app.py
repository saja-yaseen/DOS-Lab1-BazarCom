import os
import math
import sqlite3
import threading
import time
from pathlib import Path

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

DB_PATH = Path(os.getenv(
    "DB_PATH",
    str(Path(__file__).with_name("catalog.db"))
))

REPLICA_NAME = os.getenv("REPLICA_NAME", "catalog1")
ROLE = os.getenv("ROLE", "primary")
PORT = int(os.getenv("PORT", "5001"))

PRIMARY_URL = os.getenv("PRIMARY_URL", "").rstrip("/")

BACKUP_URLS = [
    url.strip().rstrip("/")
    for url in os.getenv("BACKUP_URLS", "").split(",")
    if url.strip()
]

FRONTEND_URL = os.getenv(
    "FRONTEND_URL",
    "http://127.0.0.1:5100"
).rstrip("/")

BOOKS = [
    (1, "How to get a good grade in DOS in 40 minutes a day",
     "distributed systems", 40, 10),
    (2, "RPCs for Noobs",
     "distributed systems", 50, 5),
    (3, "Xen and the Art of Surviving Undergraduate School",
     "undergraduate school", 30, 8),
    (4, "Cooking for the Impatient Undergrad",
     "undergraduate school", 20, 12),
    (5, "How to finish Project 3 on time",
     "distributed systems", 35, 15),
    (6, "Why theory classes are so hard",
     "undergraduate school", 25, 10),
    (7, "Spring in the Pioneer Valley",
     "undergraduate school", 45, 7),
]

write_lock = threading.Lock()


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                title TEXT,
                topic TEXT,
                price REAL,
                quantity INTEGER
            )
        """)

        conn.executemany(
            "INSERT OR IGNORE INTO books VALUES (?, ?, ?, ?, ?)",
            BOOKS
        )


def read_book(item_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (item_id,)
        ).fetchone()

    return dict(row) if row else None


def save_book(item_id, price, quantity):
    with connect() as conn:
        conn.execute(
            "UPDATE books SET price = ?, quantity = ? WHERE id = ?",
            (price, quantity, item_id)
        )


def elapsed_ms(started):
    return round((time.perf_counter() - started) * 1000, 3)


def invalidate_cache(item_id, phase="invalidate"):
    started = time.perf_counter()

    if not FRONTEND_URL:
        return elapsed_ms(started), True

    try:
        response = requests.post(
            f"{FRONTEND_URL}/cache/invalidate/{item_id}",
            json={"phase": phase},
            timeout=2
        )
        response.raise_for_status()
        print(
            f"[{REPLICA_NAME}] invalidate sent for book {item_id}",
            flush=True
        )
    except requests.RequestException:
        print(
            f"[{REPLICA_NAME}] could not reach frontend "
            f"to invalidate book {item_id}",
            flush=True
        )

        return elapsed_ms(started), False

    return elapsed_ms(started), True


def replicate_to_backups(item_id, price, quantity):
    synced = []

    for url in BACKUP_URLS:
        try:
            response = requests.put(
                f"{url}/replica/update/{item_id}",
                json={"price": price, "quantity": quantity},
                timeout=5
            )
            if response.status_code == 200:
                synced.append(url)
        except requests.RequestException:
            print(
                f"[{REPLICA_NAME}] backup {url} is unreachable",
                flush=True
            )

    return synced


def check_update_request(data):
    if not isinstance(data, dict):
        return "Invalid JSON"

    if "price" not in data and "quantity_change" not in data:
        return "No updates provided"

    change = data.get("quantity_change", 0)

    if not isinstance(change, int) or isinstance(change, bool):
        return "Invalid quantity change"

    if "price" in data:
        price = data["price"]
        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price < 0
        ):
            return "Invalid price"

    return None


def forward_to_primary(item_id, data):
    try:
        response = requests.patch(
            f"{PRIMARY_URL}/update/{item_id}",
            json=data,
            timeout=10
        )
        return jsonify(response.json()), response.status_code

    except requests.RequestException:
        return jsonify({"error": "Primary catalog unavailable"}), 503

    except ValueError:
        return jsonify({"error": "Invalid primary response"}), 502


def sync_from_primary():
    if ROLE == "primary" or not PRIMARY_URL:
        return

    for _ in range(10):
        try:
            response = requests.get(f"{PRIMARY_URL}/books", timeout=3)
            response.raise_for_status()
            books = response.json()

            for book in books:
                save_book(book["id"], book["price"], book["quantity"])

            print(
                f"[{REPLICA_NAME}] synced {len(books)} books "
                f"from primary",
                flush=True
            )
            return

        except (requests.RequestException, ValueError, KeyError):
            time.sleep(1)

    raise RuntimeError("Primary not reachable; refusing to serve stale catalog")


@app.get("/health")
def health():
    return jsonify({
        "service": "catalog",
        "replica": REPLICA_NAME,
        "role": ROLE
    })


@app.get("/books")
def books():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM books ORDER BY id").fetchall()

    return jsonify([dict(row) for row in rows])


@app.get("/search/<path:topic>")
def search(topic):
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title FROM books WHERE topic = ? COLLATE NOCASE",
            (topic,)
        ).fetchall()

    return jsonify([dict(row) for row in rows])


@app.get("/info/<int:item_id>")
def info(item_id):
    book = read_book(item_id)

    if book is None:
        return jsonify({"error": "Book not found"}), 404

    return jsonify({
        "id": book["id"],
        "title": book["title"],
        "quantity": book["quantity"],
        "price": book["price"]
    })


@app.patch("/update/<int:item_id>")
def update(item_id):
    data = request.get_json(silent=True)

    error = check_update_request(data)
    if error:
        return jsonify({"error": error}), 400

    if ROLE != "primary":
        return forward_to_primary(item_id, data)

    with write_lock:
        book = read_book(item_id)

        if book is None:
            return jsonify({"error": "Book not found"}), 404

        new_quantity = book["quantity"] + data.get("quantity_change", 0)

        if new_quantity < 0:
            return jsonify({"error": "Not enough stock"}), 409

        new_price = data.get("price", book["price"])

        # Reject writes when a configured replica is already unreachable.
        for url in BACKUP_URLS:
            try:
                requests.get(f"{url}/health", timeout=2).raise_for_status()
            except requests.RequestException:
                return jsonify({"error": "Catalog replica unavailable", "committed": False}), 503

        invalidate_ms, invalidated = invalidate_cache(item_id, "begin")
        if not invalidated:
            return jsonify({"error": "Cache invalidation failed", "committed": False}), 503

        started = time.perf_counter()
        save_book(item_id, new_price, new_quantity)
        write_ms = elapsed_ms(started)

        started = time.perf_counter()
        synced = replicate_to_backups(item_id, new_price, new_quantity)
        replicate_ms = elapsed_ms(started)

        final_phase = "end" if len(synced) == len(BACKUP_URLS) else "failed"
        final_invalidate_ms, final_invalidated = invalidate_cache(item_id, final_phase)
        if len(synced) != len(BACKUP_URLS) or not final_invalidated:
            # Local write is durable. Do not claim success or encourage retry.
            return jsonify({
                "error": "Update committed locally; synchronization or invalidation incomplete",
                "committed": True, "replicas_synced": len(synced) + 1,
                "quantity": new_quantity, "price": new_price, "id": item_id
            }), 503

    print(
        f"[{REPLICA_NAME}] book {item_id} -> price={new_price}, "
        f"quantity={new_quantity}, synced={len(synced)}/{len(BACKUP_URLS)}",
        flush=True
    )

    return jsonify({
        "message": "Book updated successfully",
        "id": item_id,
        "title": book["title"],
        "price": new_price,
        "quantity": new_quantity,
        "replicas_synced": len(synced) + 1,
        "timing_ms": {
            "invalidate": invalidate_ms,
            "write": write_ms,
            "replicate": replicate_ms,
            "final_invalidate": final_invalidate_ms
        }
    })


@app.put("/replica/update/<int:item_id>")
def replica_update(item_id):
    data = request.get_json(silent=True)

    if (
        not isinstance(data, dict)
        or "price" not in data
        or "quantity" not in data
    ):
        return jsonify({"error": "Invalid replication message"}), 400

    if read_book(item_id) is None:
        return jsonify({"error": "Book not found"}), 404

    _, invalidated = invalidate_cache(item_id)
    if not invalidated:
        return jsonify({"error": "Cache invalidation failed"}), 503
    save_book(item_id, data["price"], data["quantity"])

    print(
        f"[{REPLICA_NAME}] replicated book {item_id} -> "
        f"price={data['price']}, quantity={data['quantity']}",
        flush=True
    )

    return jsonify({"message": "Replica updated", "id": item_id})


if __name__ == "__main__":
    init_db()
    sync_from_primary()
    app.run(host="0.0.0.0", port=PORT, threaded=True)
