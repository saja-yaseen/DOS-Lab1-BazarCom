# Lab 2 – Performance Evaluation and Testing

## 1. Experimental Environment

The integrated Bazar.com system was tested locally using Docker Compose on Windows. The system consists of one frontend, two catalog replicas, and two order replicas.

The frontend uses round-robin load balancing and an in-memory LRU cache with a capacity of five books. Response times were measured using curl and converted to milliseconds.

## 2. Query Performance

A total of 100 sequential lookup requests were executed for each cache configuration using book ID 4. The uncached experiment used the cache bypass option, while the cached experiment included the initial cache miss.

| Configuration | Requests | Average (ms) | Minimum (ms) | Maximum (ms) |
|---|---:|---:|---:|---:|
| Without Cache | 100 | 16.444 | 5.585 | 35.461 |
| With Cache | 100 | 12.104 | 3.190 | 33.476 |

The average query latency decreased by 26.4%, corresponding to approximately 1.36x speedup. The cached experiment achieved 99 cache hits and one cache miss, resulting in a 99% hit rate.

![Average Query Latency](dina_query_latency.png)

## 3. Purchase Performance

Five successful purchases were executed for each configuration using book ID 5. Before each purchase, a lookup request was issued. Only the purchase response time was measured.

For the uncached experiment, caching and cache invalidation notifications were disabled while backend replication remained active.

| Configuration | Purchases | Average (ms) | Minimum (ms) | Maximum (ms) |
|---|---:|---:|---:|---:|
| Without Cache | 5 | 76.845 | 53.580 | 100.709 |
| With Cache | 5 | 68.930 | 56.936 | 78.714 |

The observed average purchase latency was 10.3% lower in the cached configuration. However, the small sample size, separate test runs, container recreation, and runtime variability prevent attributing this difference directly to caching.

Purchases are always processed by the backend and are never served from the cache.

![Average Purchase Latency](dina_purchase_latency.png)

## 4. Functional and Consistency Testing

| Test | Observed Result |
|---|---|
| Full system deployment | All five services running |
| Cache hit and miss | First lookup MISS, repeated lookup HIT |
| Catalog load balancing | Requests distributed between both replicas |
| Order load balancing | Purchases distributed between both replicas |
| Cache invalidation | Cached book removed after purchase |
| LRU eviction | Least recently used book removed when capacity exceeded |
| Replica consistency | Matching stock quantities after successful purchases |
| Update in progress | HTTP 503 during simulated pending update |
| Update completion | Lookup resumes after simulated completion |
| Failed synchronization | HTTP 503 during simulated failed update |

The pending and failed update tests were performed using simulated invalidation callbacks. They verify frontend behavior but do not constitute complete distributed failure or concurrency testing.

Execution screenshots are available in [Dina's test evidence](../dina_screenshots/). Backend replication tests are documented in [Backend Test Results](../backend_test_results.md).

## 5. Cache Invalidation Overhead

A cached book was updated through the primary catalog using a zero quantity change. This exercised the update and replication protocol without consuming inventory.

| Operation | Latency (ms) |
|---|---:|
| Initial Invalidation | 10.730 |
| Database Write | 0.629 |
| Replication | 21.797 |
| Final Invalidation | 2.032 |
| Primary Invalidation Overhead | 12.762 |

Three invalidation notifications were observed. Both catalog replicas completed synchronization, and the cache entry was removed.

The measured primary invalidation overhead is the sum of the initial and final invalidation times. The backup invalidation is included within the replication time and was not measured separately.

![Cache Consistency Timing](dina_invalidation_overhead.png)

## 6. Lookup Latency After Invalidation

| Request | Cache Status | Latency (ms) |
|---|---|---:|
| First lookup | MISS | 25.794 |
| Second lookup | HIT | 37.653 |

Both requests returned HTTP 200 and the expected book information. The first lookup retrieved the book from a catalog replica, while the second lookup was served from the cache.

The cache hit was slower in this individual measurement. Since only one request was measured for each state, this result cannot establish typical cache performance.

![Lookup Latency After Invalidation](dina_post_invalidation_latency.png)

## 7. Raw Data and Reproducibility

- [Raw latency samples](dina_latency_samples.csv)

- [Performance summary](dina_performance_summary.csv)

- [Invalidation measurements](dina_invalidation_metrics.csv)

- [Plot generation script](dina_generate_plots.py)

The plot generation script requires Python and Matplotlib. It reads the saved CSV files and generates the four performance graphs.

## 8. Conclusion

The experiments demonstrate that caching reduced average lookup latency for the tested repeated-query workload. Round-robin load balancing distributed requests across backend replicas, while server-push invalidation removed outdated cache entries after updates.

Further experiments with larger workloads, repeated trials, concurrent clients, and controlled failure scenarios would provide stronger evidence of system performance and reliability.
