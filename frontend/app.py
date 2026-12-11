import os
import threading
import requests

from collections import OrderedDict
from urllib.parse import quote
from flask import Flask, jsonify, request

app = Flask(__name__)

# Backend replica addresses
CATALOG_URLS = os.getenv(
    "CATALOG_URLS",
    "http://127.0.0.1:5201,http://127.0.0.1:5202"
).split(",")

ORDER_URLS = os.getenv(
    "ORDER_URLS",
    "http://127.0.0.1:5203,http://127.0.0.1:5204"
).split(",")

# Cache configuration
CACHE_SIZE = int(os.getenv("CACHE_SIZE", "5"))
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "true").lower() == "true"

cache = OrderedDict()
cache_lock = threading.Lock()
balance_lock = threading.Lock()

catalog_index = 0
order_index = 0
cache_generation = 0

# Track updates to prevent inconsistent reads
pending_updates = set()
failed_updates = set()

stats = {
    "hits": 0,
    "misses": 0,
    "invalidations": 0,
    "evictions": 0
}


# Round-robin load balancing
def next_replica(service):
    global catalog_index, order_index

    with balance_lock:
        if service == "catalog":
            url = CATALOG_URLS[catalog_index % len(CATALOG_URLS)]
            catalog_index += 1
        else:
            url = ORDER_URLS[order_index % len(ORDER_URLS)]
            order_index += 1

    return url.strip().rstrip("/")


# Send read requests to catalog replicas
def catalog_request(path):
    first = next_replica("catalog")

    urls = [first] + [
        url.strip().rstrip("/")
        for url in CATALOG_URLS
        if url.strip().rstrip("/") != first
    ]

    for url in urls:
        try:
            response = requests.get(
                f"{url}{path}", timeout=5
            )

            if response.status_code >= 500:
                continue

            print(
                f"[Frontend] Catalog request: {url}{path}",
                flush=True
            )

            return response.json(), response.status_code, url

        except (requests.RequestException, ValueError):
            continue

    return {"error": "Catalog unavailable"}, 503, None


# Health endpoint
@app.get("/health")
def health():
    return jsonify({
        "service": "frontend",
        "cache_enabled": CACHE_ENABLED
    })


# Search books without caching
@app.get("/search/<path:topic>")
def search(topic):
    data, status, replica = catalog_request(
        f"/search/{quote(topic, safe='')}"
    )

    response = jsonify(data)
    response.headers["X-Cache"] = "BYPASS"

    if replica:
        response.headers["X-Replica"] = replica

    return response, status


# Book lookup with LRU caching
@app.get("/info/<int:item_id>")
def info(item_id):

    use_cache = (
        CACHE_ENABLED
        and request.args.get("cache") != "off"
    )

    with cache_lock:

        # Prevent reads during replica synchronization.
        if item_id in pending_updates:
            return jsonify({
                "error": "Book update in progress"
            }), 503

        # Prevent reads after incomplete synchronization.
        if item_id in failed_updates:
            return jsonify({
                "error": "Book synchronization incomplete"
            }), 503

        generation = cache_generation

        if use_cache and item_id in cache:
            cache.move_to_end(item_id)
            stats["hits"] += 1

            print(f"[Cache] HIT book {item_id}", flush=True)

            response = jsonify(cache[item_id])
            response.headers["X-Cache"] = "HIT"

            return response

        if use_cache:
            stats["misses"] += 1

    # Do not hold the cache lock during network requests.
    data, status, replica = catalog_request(
        f"/info/{item_id}"
    )

    with cache_lock:

        # Reject results if an update occurred during the read.
        if (
            item_id in pending_updates
            or item_id in failed_updates
            or generation != cache_generation
        ):
            return jsonify({
                "error": "Concurrent update; retry lookup"
            }), 503

        if use_cache and status == 200:
            cache[item_id] = data
            cache.move_to_end(item_id)

            # Remove the least recently used item.
            if len(cache) > CACHE_SIZE:
                removed, _ = cache.popitem(last=False)
                stats["evictions"] += 1

                print(
                    f"[Cache] EVICTED book {removed}",
                    flush=True
                )

        cache_status = "MISS" if use_cache else "BYPASS"

        print(
            f"[Cache] {cache_status} book {item_id}",
            flush=True
        )

        response = jsonify(data)
        response.headers["X-Cache"] = cache_status

        if replica:
            response.headers["X-Replica"] = replica

        return response, status


# Server-push cache invalidation
@app.post("/cache/invalidate/<int:item_id>")
def invalidate(item_id):
    global cache_generation

    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return jsonify({
            "error": "Invalid JSON"
        }), 400

    phase = data.get("phase", "invalidate")

    if phase not in ("begin", "end", "failed", "invalidate"):
        return jsonify({
            "error": "Invalid invalidation phase"
        }), 400

    with cache_lock:
        cache_generation += 1
        removed = cache.pop(item_id, None)
        stats["invalidations"] += 1

        # Before modifying catalog data.
        if phase == "begin":
            pending_updates.add(item_id)

        # After successful synchronization.
        elif phase == "end":
            pending_updates.discard(item_id)
            failed_updates.discard(item_id)

        # If synchronization fails.
        elif phase == "failed":
            pending_updates.discard(item_id)
            failed_updates.add(item_id)

        # Ordinary invalidation does not change update state.

    print(
        f"[Cache] INVALIDATE book {item_id} | phase={phase}",
        flush=True
    )

    return jsonify({
        "message": "Cache invalidated",
        "book_id": item_id,
        "phase": phase,
        "removed": removed is not None
    })


# Display cache contents and statistics
@app.get("/cache/stats")
def cache_stats():
    with cache_lock:
        total = stats["hits"] + stats["misses"]

        return jsonify({
            **stats,
            "enabled": CACHE_ENABLED,
            "capacity": CACHE_SIZE,
            "size": len(cache),
            "cached_ids": list(cache.keys()),
            "pending_updates": sorted(pending_updates),
            "failed_updates": sorted(failed_updates),
            "hit_rate": round(
                stats["hits"] / total * 100, 2
            ) if total else 0
        })


# Clear cache for controlled experiments
@app.post("/cache/clear")
def clear_cache():
    global cache_generation

    with cache_lock:
        cache.clear()
        cache_generation += 1

        for key in stats:
            stats[key] = 0

        # Do not clear pending or failed update states.
        # Clearing cache must not bypass consistency protection.

    return jsonify({"message": "Cache cleared"})


# Purchase requests are never cached
@app.post("/purchase/<int:item_id>")
def purchase(item_id):
    data = request.get_json(silent=True)

    if data is None:
        data = {}

    if not isinstance(data, dict):
        return jsonify({
            "error": "Invalid JSON"
        }), 400

    url = next_replica("order")

    try:
        response = requests.post(
            f"{url}/purchase/{item_id}",
            json=data,
            timeout=30
        )

        print(
            f"[Frontend] Purchase sent to {url}",
            flush=True
        )

        result = jsonify(response.json())
        result.headers["X-Replica"] = url
        result.headers["X-Cache"] = "BYPASS"

        return result, response.status_code

    except requests.RequestException:
        # Do not retry a write with an unknown outcome.
        return jsonify({
            "error": "Purchase outcome unknown; do not retry blindly"
        }), 503

    except ValueError:
        return jsonify({
            "error": "Invalid order response"
        }), 502


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        threaded=True
    )
