import os
import sqlite3
import time
import uuid
from pathlib import Path

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

DB_PATH = Path(os.getenv(
    "DB_PATH",
    str(Path(__file__).with_name("orders.db"))
))

REPLICA_NAME = os.getenv("REPLICA_NAME", "order1")
PORT = int(os.getenv("PORT", "5003"))

CATALOG_URLS = [
    url.strip().rstrip("/")
    for url in os.getenv(
        "CATALOG_URLS",
        "http://127.0.0.1:5101,http://127.0.0.1:5102"
    ).split(",")
    if url.strip()
]

PEER_URLS = [
    url.strip().rstrip("/")
    for url in os.getenv("PEER_URLS", "").split(",")
    if url.strip()
]


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                book_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                replica TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


def save_order(order):
    with connect() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO orders
                (id, book_id, quantity, price, replica, created_at)
            VALUES
                (:id, :book_id, :quantity, :price, :replica, :created_at)
            """,
            order
        )


def all_orders():
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY created_at, id"
        ).fetchall()

    return [dict(row) for row in rows]


def call_catalog(method, path, body=None):
    for url in CATALOG_URLS:
        try:
            return requests.request(
                method,
                f"{url}{path}",
                json=body,
                timeout=10
            )
        except requests.RequestException:
            print(f"[{REPLICA_NAME}] catalog {url} request failed", flush=True)
            # A write may already have executed; never retry it blindly.
            if method != "GET":
                return None

    return None


def replicate_to_peers(order):
    synced = 0

    for url in PEER_URLS:
        try:
            response = requests.post(
                f"{url}/replica/orders",
                json=order,
                timeout=5
            )
            if response.status_code == 200:
                synced += 1
        except requests.RequestException:
            print(f"[{REPLICA_NAME}] peer {url} is unreachable", flush=True)

    return synced


def sync_from_peers():
    for url in PEER_URLS:
        for _ in range(5):
            try:
                response = requests.get(f"{url}/orders", timeout=3)
                response.raise_for_status()
                orders = response.json()

                for order in orders:
                    save_order(order)

                print(
                    f"[{REPLICA_NAME}] synced {len(orders)} orders "
                    f"from {url}",
                    flush=True
                )
                break

            except (requests.RequestException, ValueError, KeyError):
                time.sleep(1)


@app.get("/health")
def health():
    return jsonify({"service": "order", "replica": REPLICA_NAME})


@app.get("/orders")
def orders():
    return jsonify(all_orders())


@app.post("/replica/orders")
def replica_orders():
    order = request.get_json(silent=True)

    required = {"id", "book_id", "quantity", "price", "replica", "created_at"}

    if not isinstance(order, dict) or not required.issubset(order):
        return jsonify({"error": "Invalid replication message"}), 400

    save_order(order)

    print(
        f"[{REPLICA_NAME}] replicated order {order['id']} "
        f"from {order['replica']}",
        flush=True
    )

    return jsonify({"message": "Order replicated", "id": order["id"]})


@app.post("/purchase/<int:item_id>")
def purchase(item_id):
    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    quantity = data.get("quantity", 1)

    if type(quantity) is not int or quantity <= 0:
        return jsonify({"error": "Invalid quantity"}), 400

    for url in PEER_URLS:
        try:
            requests.get(f"{url}/health", timeout=2).raise_for_status()
        except requests.RequestException:
            return jsonify({"error": "Order replica unavailable", "committed": False}), 503

    info_response = call_catalog("GET", f"/info/{item_id}")

    if info_response is None:
        return jsonify({"error": "Catalog service unavailable"}), 503

    if info_response.status_code == 404:
        return jsonify({"error": "Book not found"}), 404

    if info_response.status_code != 200:
        return jsonify({"error": "Catalog query failed"}), 502

    book = info_response.json()

    if book["quantity"] < quantity:
        return jsonify({"error": "Not enough stock"}), 409

    update_response = call_catalog(
        "PATCH",
        f"/update/{item_id}",
        {"quantity_change": -quantity}
    )

    if update_response is None:
        return jsonify({"error": "Catalog update outcome unknown; do not retry blindly"}), 503

    if update_response.status_code in (404, 409):
        return jsonify(update_response.json()), update_response.status_code

    if update_response.status_code != 200:
        return jsonify({"error": "Catalog update failed or incomplete", "catalog_result": update_response.json()}), update_response.status_code

    updated_book = update_response.json()

    order = {
        "id": uuid.uuid4().hex[:12],
        "book_id": item_id,
        "quantity": quantity,
        "price": updated_book["price"],
        "replica": REPLICA_NAME,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
    }

    try:
        save_order(order)
    except sqlite3.Error:
        call_catalog(
            "PATCH",
            f"/update/{item_id}",
            {"quantity_change": quantity}
        )
        return jsonify({"error": "Order could not be saved"}), 500

    peers_synced = replicate_to_peers(order)
    if peers_synced != len(PEER_URLS):
        return jsonify({"error": "Order saved locally; replication incomplete",
                        "committed": True, "order_id": order["id"],
                        "replicas_synced": peers_synced + 1}), 503

    print(f"bought book {book['title']}", flush=True)
    print(
        f"[{REPLICA_NAME}] order_id={order['id']}, book_id={item_id}, "
        f"quantity={quantity}, peers_synced={peers_synced}",
        flush=True
    )

    return jsonify({
        "message": "Book purchased successfully",
        "order_id": order["id"],
        "book_id": item_id,
        "quantity": quantity,
        "total_price": order["price"] * quantity,
        "handled_by": REPLICA_NAME
    }), 200


if __name__ == "__main__":
    init_db()
    sync_from_peers()
    app.run(host="0.0.0.0", port=PORT, threaded=True)
