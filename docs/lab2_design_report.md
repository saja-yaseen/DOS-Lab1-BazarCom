# Bazar.com – Lab 2 Design Report

**Course:** Distributed Operating Systems – Fall 2026

**Project:** Replication, Caching and Consistency

**Team:** Dina and Saja

## 1. System Architecture

Lab 2 extends the original Bazar.com online bookstore by introducing backend replication, frontend caching, load balancing, and cache consistency mechanisms. Three additional books were added to the original catalog, bringing the total number of books to seven.

The system consists of five Docker containers:

- One frontend server.

- Two catalog replicas.

- Two order replicas.

All services are implemented using Python and Flask and communicate through HTTP REST APIs with JSON responses. Each backend replica maintains its own SQLite database in a dedicated persistent Docker volume.

The frontend acts as the client entry point and contains an integrated in-memory cache.

```text

                    Client

                       |

                   Frontend

                 (LRU Cache)

                       |

             Round-Robin Balancing

              /                  \

       Catalog Services       Order Services

       /             \        /            \

   Catalog 1 <--> Catalog 2  Order 1 <--> Order 2

       Primary      Backup

```

Order services communicate with the catalog services to process inventory updates. Catalog replicas communicate with the frontend to invalidate cached book information.

## 2. Backend Replication

Catalog replication follows a primary-backup architecture. Catalog 1 acts as the primary writer, while Catalog 2 forwards external update requests to the primary.

The primary uses a write lock to serialize inventory updates and prevent negative stock quantities. After updating its local database, it sends the resulting book information to the backup replica. The backup also obtains a catalog snapshot from the primary during startup.

Both order replicas accept purchase requests. A successful purchase updates the catalog inventory and creates an order record with a unique identifier. The order record is replicated to the peer order server using the same identifier to prevent duplicate records during replication.

Peer availability is checked before writes. Known peer failures cause requests to be rejected rather than intentionally proceeding with unavailable replicas.

## 3. Frontend Load Balancing and Caching

The frontend implements round-robin load balancing using separate counters for catalog and order replicas.

Search requests and uncached lookup requests are distributed between the catalog replicas. Purchase requests are distributed between the order replicas. Cache hits are served locally without contacting a catalog server.

The cache uses Python's OrderedDict and stores recently accessed book information, including book ID, title, price, and available quantity.

The cache capacity is configurable and defaults to five books. When the cache is full, the Least Recently Used (LRU) replacement policy removes the least recently accessed entry.

Thread locks protect shared cache state and load-balancing counters.

The frontend provides cache statistics, including hits, misses, hit rate, invalidations, evictions, and cached book IDs.

Search and purchase requests are not cached.

## 4. Cache Consistency

The system uses server-push cache invalidation to prevent outdated book information from being served after catalog updates.

The primary catalog sends a begin notification before modifying its database. The frontend removes the corresponding cached entry and marks the book as having an update in progress.

The primary updates its database and replicates the new values to the backup. The backup also invalidates the corresponding cache entry before writing.

After successful replication, the primary sends an end notification, allowing frontend lookups for the book to resume.

If replication is incomplete, a failed notification marks the book as unavailable for frontend lookups until its synchronization state is resolved.

The frontend returns HTTP 503 for lookups involving pending or failed updates. A cache generation counter also prevents an overlapping lookup from inserting outdated information after an invalidation.

These mechanisms improve consistency during normal operation and detected failures. They do not constitute a fully fault-tolerant distributed transaction protocol.

## 5. Testing and Performance Evaluation

Functional testing verified backend replication, catalog and order load balancing, cache hits and misses, LRU eviction, cache invalidation, and matching inventory values after successful purchases.

Simulated invalidation callbacks were also used to verify frontend behavior during pending and failed updates.

The following performance results were obtained using local Docker containers:

| Operation | Without Cache | With Cache |
|---|---:|---:|
| Average Query Latency | 16.444 ms | 12.104 ms |
| Average Purchase Latency | 76.845 ms | 68.930 ms |

The query experiment used 100 requests per configuration and achieved a 99% cache hit rate. Average query latency decreased by 26.4%.

The purchase experiment used five purchases per configuration. The observed average latency decreased by 10.3%, but the small sample size and separate test runs prevent attributing this improvement directly to caching.

The measured primary cache invalidation overhead was 12.762 ms. The first lookup after invalidation was a cache miss with a latency of 25.794 ms.

Detailed measurements, experimental limitations, raw data, and graphs are available in the performance results document.

## 6. Design Trade-offs and Future Improvements

Integrating the cache into the frontend avoids the communication overhead of a separate cache service. However, the cache is volatile and the single frontend remains a potential point of failure.

Round-robin load balancing is simple and distributes requests across replicas, but it does not consider server workload or response time.

Primary-backup replication simplifies catalog write ordering but makes write availability dependent on the primary and required peers.

Synchronous invalidation and replication improve consistency at the cost of additional write latency. Rejecting lookups during updates also reduces temporary read availability.

Network failures after a local database commit can still produce incomplete distributed operations. Pending and failed cache states are stored in memory and are not preserved across frontend restarts.

Possible improvements include:

- Durable operation IDs and idempotent purchase requests.

- Persistent update tracking and automatic replica reconciliation.

- Version-based cache consistency and per-book generation counters.

- Consensus-based replication or coordinated distributed commit.

- Health-aware load balancing and frontend redundancy.

- Larger performance experiments with concurrent clients and repeated failure tests.

## 7. How to Run the System

Docker Desktop and Docker Compose are required.

From the repository root, run:

```powershell

docker compose up -d --build

docker compose ps

```

The services use the following host ports:

| Service | Host Port |
|---|---:|
| Frontend | 5200 |
| Catalog 1 | 5201 |
| Catalog 2 | 5202 |
| Order 1 | 5203 |
| Order 2 | 5204 |

Example commands using Windows PowerShell:

```powershell

curl.exe http://localhost:5200/health

curl.exe http://localhost:5200/search/distributed%20systems

curl.exe -i http://localhost:5200/info/4

curl.exe -i http://localhost:5200/info/4

curl.exe http://localhost:5200/cache/stats

curl.exe -X POST http://localhost:5200/purchase/4

curl.exe http://localhost:5201/info/4

curl.exe http://localhost:5202/info/4

```

The first lookup after clearing the cache should produce a MISS, while a repeated lookup without an intervening update should produce a HIT.

A purchase changes the stored inventory and requires sufficient available stock.

To clear the frontend cache and reset its statistics:

```powershell

curl.exe -X POST http://localhost:5200/cache/clear

```

To inspect logs or stop the system:

```powershell

docker compose logs

docker compose down

```

Database volumes remain persistent unless explicitly removed.

## 8. Team Contributions and Supporting Documents

Saja implemented backend replication, database synchronization, backend failure handling, and backend testing.

Dina implemented frontend integration, round-robin load balancing, LRU caching, cache consistency coordination, integrated system testing, and performance evaluation.

Supporting documentation:

- [Backend Design](backend_design.md)

- [Backend Test Results](backend_test_results.md)

- [Backend Screenshots](screenshots/)

- [Frontend and Integration Screenshots](dina_screenshots/)

- [Performance Evaluation](performance/dina_performance_results.md)

- [Performance Summary](performance/dina_performance_summary.csv)

## 9. Conclusion

The extended Bazar.com system demonstrates replicated backend services, frontend load balancing, in-memory caching, server-push invalidation, and Docker-based deployment.

The experimental results show improved average lookup latency for repeated queries while maintaining matching inventory values after successful tested updates. The implementation also identifies distributed failure recovery and stronger transaction guarantees as important areas for future development.
