# Lab 2 — Backend Design Contribution

## Architecture and implementation

Bazar.com extends the Lab 1 bookstore with three additional books and replicated backend services. The backend uses Python, Flask, HTTP REST, and SQLite. Two catalog instances and two order instances run as separate processes. Each instance has its own persistent database in a dedicated Docker volume. The same application code is used for each instance, with its role, name and peer URLs supplied through environment variables.

The catalog stores book ID, title, topic, price and stock quantity. Catalog 1 acts as the primary writer. Catalog 2 forwards external update requests to the primary. The primary serializes updates using a process-local write lock, validates the requested price and quantity change, and rejects changes that would make inventory negative. After a local update, the primary sends the resulting price and stock quantity to the backup through `PUT /replica/update/<item_id>`. The backup obtains a catalog snapshot from the primary during startup. This approach simplifies write ordering compared with independent writes on both replicas.

Both order instances accept purchase requests. An order instance checks the catalog, requests a stock decrement, and records a successful purchase in SQLite using a generated order ID. The record is sent to the other order instance through `POST /replica/orders`. The same ID is used in both databases; insertion uses `INSERT OR IGNORE` to avoid duplicating an already stored record. Order records are sorted by creation time and ID. At startup, each order instance attempts to import records from its peer.

## Consistency and failure handling

Testing of the initial implementation revealed that a catalog update could return success even when the backup was stopped. The corrected implementation checks the availability of configured peers before starting writes. It returns HTTP 503 with `committed: false` if a required peer is already unavailable. Catalog updates also require successful initial cache invalidation when a frontend URL is configured. A final invalidation follows replication. The order service avoids blindly retrying catalog writes after an uncertain network outcome.

The corrected implementation distinguishes failures detected before writing from incomplete replication after a local commit. It favors consistency over write availability when a peer is known to be unavailable. In the tested concurrent purchase runs, the primary prevented negative inventory, and the replicated order records matched after the requests completed.

These checks are not a distributed atomic commit protocol. A peer may fail after its health check; a stock decrement or an order record can then be committed on one service while another operation fails. Reads may observe different states during replication. Startup synchronization is not a continuous repair mechanism, and order recovery is best effort. An uncertain write must not be retried blindly. Future improvements include durable operation IDs and idempotent purchase requests, a persistent recovery log, reconciliation, coordinated commit or a consensus-backed storage mechanism, and read coordination during updates.

## Running the standalone backend

From the directory containing `compose.yaml`, with Docker Desktop running:

```powershell
docker compose up -d --build
docker compose ps
```

| Service | Host port | Container port |
|---|---:|---:|
| Catalog 1 | 5201 | 5001 |
| Catalog 2 | 5202 | 5001 |
| Order 1 | 5203 | 5003 |
| Order 2 | 5204 | 5003 |

Example commands for Windows PowerShell:

```powershell
Invoke-RestMethod 'http://127.0.0.1:5201/info/2'
Invoke-RestMethod 'http://127.0.0.1:5202/info/2'
Invoke-RestMethod -Uri 'http://127.0.0.1:5203/purchase/2' -Method POST -ContentType 'application/json' -Body '{"quantity":1}'
Invoke-RestMethod 'http://127.0.0.1:5203/orders'
Invoke-RestMethod 'http://127.0.0.1:5204/orders'
```

A purchase changes the test database. The initial stock of book 2 is five on fresh volumes, not necessarily on subsequent runs. Stop the standalone services using `docker compose down` without `-v` to preserve the data.

## Integration handoff

The standalone configuration deliberately leaves `FRONTEND_URL` empty. When integrating the single frontend, configure both catalog replicas with `FRONTEND_URL: http://frontend:5000`, and configure the frontend with both catalog and both order service URLs using their internal Docker ports. The frontend must implement `POST /cache/invalidate/<item_id>` and must coordinate cache reads with updates to avoid stale values. The cache, frontend load balancing, full system consistency tests, and performance evaluation are outside this standalone milestone.

The backend test results and actual execution evidence are linked in [backend_test_results.md](backend_test_results.md). This document is a contribution to the final team design report, not a substitute for the complete two-to-three-page report and integrated performance results required by Lab 2.
