
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# Read the saved performance measurements.
BASE = Path(__file__).resolve().parent

with open(BASE / "dina_performance_summary.csv",
          encoding="utf-8-sig", newline="") as f:
    summary = list(csv.DictReader(f))

with open(BASE / "dina_invalidation_metrics.csv",
          encoding="utf-8-sig", newline="") as f:
    metrics = {
        row["Metric"]: float(row["Latency_ms"])
        for row in csv.DictReader(f)
    }


# Generate and save a labeled bar chart.
def save_chart(labels, values, title, filename, ylabel, note):
    fig, ax = plt.subplots(figsize=(9, 5.5))

    bars = ax.bar(
        labels,
        values,
        color=["#64748b", "#2563eb", "#0d9488", "#f59e0b"][:len(values)],
        width=0.55
    )

    ax.set_title(title, fontsize=15, fontweight="bold", pad=18)
    ax.set_ylabel(ylabel)
    ax.set_ylim(0, max(values) * 1.25)
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.set_axisbelow(True)

    ax.bar_label(
        bars,
        labels=[f"{value:.3f} ms" for value in values],
        padding=5,
        fontsize=10
    )

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.text(0.5, 0.025, note, ha="center", fontsize=9)
    fig.tight_layout(rect=[0, 0.07, 1, 1])

    output = BASE / filename

    # Avoid overwriting an existing graph.
    if output.exists():
        plt.close(fig)
        raise FileExistsError(output)

    fig.savefig(output, dpi=200, bbox_inches="tight")
    plt.close(fig)

    print(f"Created: {filename}")


def average(operation, cache):
    return next(
        float(row["Average_ms"])
        for row in summary
        if row["Operation"] == operation
        and row["Cache"] == cache
    )


# Graph 1: Average query latency.
save_chart(
    ["Without Cache", "With Cache"],
    [
        average("Query", "Without Cache"),
        average("Query", "With Cache")
    ],
    "Average Query Latency",
    "dina_query_latency.png",
    "Average latency (ms)",
    "100 sequential requests per configuration"
)


# Graph 2: Average purchase latency.
save_chart(
    ["Without Cache", "With Cache"],
    [
        average("Purchase", "Without Cache"),
        average("Purchase", "With Cache")
    ],
    "Average Purchase Latency",
    "dina_purchase_latency.png",
    "Average latency (ms)",
    "5 purchases per configuration; separate test runs"
)


# Graph 3: Cache consistency timing.
save_chart(
    [
        "Initial\nInvalidation",
        "Database\nWrite",
        "Replication",
        "Final\nInvalidation"
    ],
    [
        metrics["Initial Invalidation"],
        metrics["Database Write"],
        metrics["Replication"],
        metrics["Final Invalidation"]
    ],
    "Cache Consistency and Update Timing",
    "dina_invalidation_overhead.png",
    "Latency (ms)",
    "Single update; primary invalidation overhead = "
    f"{metrics['Primary Invalidation Overhead']:.3f} ms"
)


# Graph 4: Lookup latency after invalidation.
save_chart(
    ["First Lookup (MISS)", "Second Lookup (HIT)"],
    [
        metrics["Lookup After Invalidation MISS"],
        metrics["Subsequent Lookup HIT"]
    ],
    "Lookup Latency After Cache Invalidation",
    "dina_post_invalidation_latency.png",
    "Latency (ms)",
    "One measured request per cache state"
)

print("All four performance graphs generated successfully.")
