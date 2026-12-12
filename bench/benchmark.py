#!/usr/bin/env python3
"""Benchmark the three Clockwork Protocol policies on shared scenarios.

Scenarios (ample energy, tight energy, many tasks, mixed periods) are run
against every policy (clockwork, timer_wheel, cron) over several seeds;
numeric metrics are averaged across seeds and written to bench/results.json.

If the core package (clockwork.core) is absent this script refuses to run:
it exits 2 and writes nothing, rather than fabricating results.
"""

import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

POLICIES = ("clockwork", "timer_wheel", "cron")
SEEDS = (1, 42, 1337)
METRICS = (
    "missed",
    "deferred",
    "jitter_mean",
    "jitter_p95",
    "jitter_max",
    "fairness",
    "energy_used",
    "windings",
)


def load_core():
    """Import the core, or exit 2 (no fabricated results) if it is absent."""
    try:
        from clockwork import core
    except ImportError as exc:
        print(
            "error: clockwork core is absent (%s); refusing to benchmark "
            "or fabricate results" % exc,
            file=sys.stderr,
        )
        raise SystemExit(2)
    return core


def _many_tasks(core):
    tasks = []
    for i in range(50):
        period = 1 + (i * 7) % 23
        tasks.append(
            core.Task(
                name="task-%02d" % i,
                period=period,
                cost=1 + (i % 5),
                jewel=(i % 10 == 0),
                phase=i % period,
            )
        )
    return tasks


def _mixed_period_tasks(core):
    periods = (1, 2, 3, 5, 7, 11, 13, 17, 29, 31)
    return [
        core.Task(
            name="gear-%d" % period,
            period=period,
            cost=1 + (index % 4),
            jewel=(period in (1, 7)),
            phase=index % period,
        )
        for index, period in enumerate(periods)
    ]


def scenarios(core):
    """Return {name: (tasks, horizon, kwargs)}; identical for all policies."""
    return {
        "ample_energy": (
            core.default_tasks(),
            1000,
            {"energy_capacity": 100000, "wind_interval": 100, "poll_interval": 10},
        ),
        "tight_energy": (
            core.default_tasks(),
            1000,
            {"energy_capacity": 30, "wind_interval": 100, "poll_interval": 10},
        ),
        "many_tasks": (
            _many_tasks(core),
            1000,
            {"energy_capacity": 1500, "wind_interval": 50, "poll_interval": 10},
        ),
        "mixed_periods": (
            _mixed_period_tasks(core),
            1000,
            {"energy_capacity": 400, "wind_interval": 60, "poll_interval": 10},
        ),
    }


def run_benchmark(core):
    """Run every scenario x policy x seed; return the averaged results dict."""
    results = {"seeds": list(SEEDS), "policies": list(POLICIES), "scenarios": {}}
    for name, (tasks, horizon, kwargs) in scenarios(core).items():
        results["scenarios"][name] = {"horizon": horizon, "policies": {}}
        for policy in POLICIES:
            per_seed = [
                core.run_schedule(policy, tasks, horizon, seed=seed, **kwargs)
                for seed in SEEDS
            ]
            averaged = {
                metric: statistics.fmean(float(r[metric]) for r in per_seed)
                for metric in METRICS
            }
            averaged["total_runs"] = statistics.fmean(
                float(sum(r["runs"].values())) for r in per_seed
            )
            averaged["total_expected"] = statistics.fmean(
                float(sum(r["expected"].values())) for r in per_seed
            )
            results["scenarios"][name]["policies"][policy] = averaged
    return results


def main(argv=None):
    core = load_core()
    results = run_benchmark(core)
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("wrote %s" % out_path)
    for name, scenario in results["scenarios"].items():
        for policy in POLICIES:
            m = scenario["policies"][policy]
            print(
                "%-14s %-12s runs=%.1f/%.1f missed=%.1f deferred=%.1f "
                "jitter_mean=%.3f jitter_p95=%.3f fairness=%.3f"
                % (
                    name,
                    policy,
                    m["total_runs"],
                    m["total_expected"],
                    m["missed"],
                    m["deferred"],
                    m["jitter_mean"],
                    m["jitter_p95"],
                    m["fairness"],
                )
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
