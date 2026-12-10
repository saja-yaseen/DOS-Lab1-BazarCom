# Lab 2 — Backend Test Results

**Scope:** Catalog and Order replication, inventory consistency, failure handling, and independent Docker deployment. The tests below were run on the student's Windows machine. Tests on ports 5101–5104 used the full development stack; the final standalone test used ports 5201–5204 with caching disabled. The original and corrected versions are distinguished below.

## 1. Catalog replication (original implementation)

Book 2 (`RPCs for Noobs`) started with quantity 5 in both replicas. A PATCH request to Catalog 1 with `{"quantity_change":2}` increased both quantities to 7. A PATCH request to Catalog 2 with `{"quantity_change":3}` increased both quantities to 10; the response reported `replicas_synced: 2`.

![Initial Catalog 1](screenshots/01a_catalog1_initial_stock_5.webp)
![Initial Catalog 2](screenshots/01b_catalog2_initial_stock_5.webp)
![Catalog 1 after update](screenshots/02a_catalog1_after_update_stock_7.webp)
![Catalog 2 after update](screenshots/02b_catalog2_after_update_stock_7.webp)
![Catalog 1 after reverse update](screenshots/03a_catalog1_after_reverse_update_stock_10.webp)
![Catalog 2 after reverse update](screenshots/03b_catalog2_after_reverse_update_stock_10.webp)

## 2. New books (original implementation)

All three new book IDs returned matching data on both replicas.

| ID | Title | Price | Initial quantity |
|---|---|---:|---:|
| 5 | How to finish Project 3 on time | 35 | 15 |
| 6 | Why theory classes are so hard | 25 | 10 |
| 7 | Spring in the Pioneer Valley | 45 | 7 |

![New books](screenshots/04_new_books_both_catalogs.webp)

## 3. Order replication (original implementation)

One purchase through Order 1 and one through Order 2 reduced the stock from 10 to 9 and then to 8 in both catalogs. The two order replicas returned matching records, including order IDs `6620d6f52617` and `fccd06be3d96`.

![Purchase through Order 1](screenshots/05a_order1_purchase_and_stock_9.webp)
![Matching first order](screenshots/05b_order1_replicated_order_record.webp)
![Catalog 1 after Order 2 purchase](screenshots/06a_catalog1_after_order2_purchase_stock_8.webp)
![Catalog 2 after Order 2 purchase](screenshots/06b_catalog2_after_order2_purchase_stock_8.webp)

## 4. Concurrent purchases and insufficient stock (original implementation)

Ten purchase requests were launched using PowerShell background jobs, alternating the order replicas. Eight succeeded and two returned HTTP 409 Conflict. Both catalog quantities reached zero. Each order replica contained ten total orders (two earlier purchases plus eight new purchases), and `Compare-Object` returned no differences. The job launches exercise concurrent clients but do not establish that every request overlapped.

![Concurrent purchase requests](screenshots/07a_concurrent_purchase_test_commands.webp)
![Eight successful and two rejected requests](screenshots/07b_concurrent_purchase_results_and_terminal_typo.webp)

The red PowerShell error in the preceding screenshot was caused by accidentally joining two shell commands, not by the application.

![Catalog 1 final stock](screenshots/07c_catalog1_stock_0.webp)
![Catalog 2 final stock](screenshots/07d_catalog2_stock_0.webp)
![Matching order records](screenshots/08_order_records_match_10.webp)

## 5. Failure and recovery (original implementation)

Catalog 2 was deliberately stopped. An update to Catalog 1 increased stock from zero to five and returned success despite reporting only one synchronized replica. This exposed incomplete replication during failure. After restarting Catalog 2, both quantities were five, and its log reported `synced 7 books from primary`.

![Incomplete replication before correction](screenshots/09_catalog_failure_before_fix.webp)
![Recovery and matching quantities](screenshots/10a_catalog_recovery_and_stock_5.webp)
![Recovery log](screenshots/10b_catalog_recovery_logs.webp)

## 6. Failure handling (corrected implementation)

With Catalog 2 stopped, a stock increase was rejected with `Catalog replica unavailable` and `committed: false`. Catalog 1 remained at five. After Catalog 2 was restarted, both replicas returned five. With Order 2 stopped, a purchase through Order 1 was rejected with `Order replica unavailable` and `committed: false`. Following restart, inventory remained five in both catalog replicas, and an ordinary purchase reduced it to four. The two order logs then contained eleven matching records.

![Stock unchanged after rejected update](screenshots/11a_catalog1_stock_5_after_rejected_update.webp)
![Stopped Catalog 2](screenshots/11b_catalog2_stopped_connection_refused.webp)
![Recovered Catalog 2](screenshots/12a_catalog2_recovered_stock_5.webp)
![Catalog 1 confirmation](screenshots/12b_catalog1_stock_5_confirmation.webp)
![Rejected purchase with Order 2 stopped](screenshots/13_order_failure_rejected_purchase_after_fix.webp)
![Stock after Order recovery](screenshots/14a_stock_5_after_order_recovery.webp)
![Successful purchase after correction](screenshots/14b_successful_purchase_after_fix.webp)
![Catalog 1 after purchase](screenshots/14c_catalog1_stock_4_after_purchase.webp)
![Catalog 2 after purchase](screenshots/14d_catalog2_stock_4_after_purchase.webp)
![Matching eleven order records](screenshots/15_order_records_match_11_after_fix.webp)

## 7. Regression test (corrected implementation)

Six purchase requests were launched using PowerShell jobs with four items available. Four succeeded and two returned HTTP 409 Conflict. Both catalog replicas reported zero stock and both order replicas contained fifteen orders. The final comparison returned no differences.

![Regression purchase results](screenshots/16a_concurrent_purchase_results_after_fix.webp)
![Final stock and matching order records](screenshots/16b_final_stock_0_and_order_records_match_15.webp)

## 8. Standalone backend deployment (corrected implementation)

Four containers were built and started using a separate Compose project with fresh volumes. The frontend was not started and `FRONTEND_URL` was empty. Catalog replicas were exposed on ports 5201 and 5202; order replicas on 5203 and 5204.

![Four standalone containers running](screenshots/17_standalone_backend_four_containers_running.webp)

The following is an excerpt of the actual terminal output supplied during the standalone test (spacing normalized):

```text
GET http://127.0.0.1:5201/info/2 -> quantity: 5
GET http://127.0.0.1:5202/info/2 -> quantity: 5

POST http://127.0.0.1:5203/purchase/2
book_id     : 2
handled_by  : order1
message     : Book purchased successfully
order_id    : dc8bd1249e32
quantity    : 1
total_price : 50.0

GET http://127.0.0.1:5201/info/2 -> quantity: 4
GET http://127.0.0.1:5202/info/2 -> quantity: 4

GET http://127.0.0.1:5203/orders
GET http://127.0.0.1:5204/orders
Both returned:
book_id    : 2
created_at : 2026-12-10 23:01:53
id         : dc8bd1249e32
price      : 50.0
quantity   : 1
replica    : order1
```

Additional local evidence: [Backend logs](backend_logs.txt) and [Docker status](docker_status.txt). The screenshots numbered 18a and 18b in the archive show the full-stack ports (5102 and 5101), not the standalone deployment; they are not evidence of this final test.

## 9. Summary

| Test | Observed result |
|---|---|
| Catalog replication in both directions | Passed |
| Three additional books | Passed |
| Order replication in both directions | Passed |
| Concurrent purchase jobs and insufficient stock | Passed in the tested runs |
| Replica unavailable before write (original version) | Incomplete replication detected |
| Catalog restart recovery (original version) | Passed |
| Reject writes when a replica is already unavailable (corrected version) | Passed in tested cases |
| Corrected-version purchase regression | Passed |
| Standalone backend purchase and replication | Passed |

These results do not establish strong consistency in every failure or concurrency scenario. Cache consistency, frontend load balancing, and comparative performance measurements remain for the integrated system and must be evaluated separately.
