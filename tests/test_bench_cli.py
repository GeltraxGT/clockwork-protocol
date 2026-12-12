"""Slice B tests: benchmark + CLI. Skip cleanly while the core is absent."""

import importlib.util
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    from clockwork import core  # noqa: F401

    CORE_PRESENT = True
except ImportError:
    CORE_PRESENT = False


def load_benchmark():
    path = os.path.join(ROOT, "bench", "benchmark.py")
    spec = importlib.util.spec_from_file_location("benchmark", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args):
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "bin", "clockwork"), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


@unittest.skipUnless(CORE_PRESENT, "clockwork core absent (Slice A not merged yet)")
class TestBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bench = load_benchmark()
        cls.results = cls.bench.run_benchmark(core)

    def test_scenarios_cover_contract_set(self):
        bench = load_benchmark()
        names = set(bench.scenarios(core))
        self.assertEqual(
            names,
            {"ample_energy", "tight_energy", "many_tasks", "mixed_periods"},
        )

    def test_run_benchmark_structure_and_averaging(self):
        bench, results = self.bench, self.results
        self.assertEqual(results["seeds"], list(bench.SEEDS))
        for scenario in results["scenarios"].values():
            self.assertEqual(set(scenario["policies"]), set(bench.POLICIES))
            for metrics in scenario["policies"].values():
                for metric in bench.METRICS:
                    self.assertIn(metric, metrics)
                    self.assertIsInstance(metrics[metric], float)
                self.assertGreater(metrics["total_expected"], 0)

    def test_ample_energy_clockwork_has_zero_jitter(self):
        results = self.results
        clockwork = results["scenarios"]["ample_energy"]["policies"]["clockwork"]
        self.assertEqual(clockwork["jitter_mean"], 0.0)
        self.assertEqual(clockwork["missed"], 0.0)


@unittest.skipUnless(CORE_PRESENT, "clockwork core absent (Slice A not merged yet)")
class TestCli(unittest.TestCase):
    def test_sim_prints_policy_comparison(self):
        completed = run_cli("sim", "--horizon", "100")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for policy in ("clockwork", "timer_wheel", "cron"):
            self.assertIn(policy, completed.stdout)

    def test_demo_succeeds(self):
        completed = run_cli("demo")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Clockwork Protocol demo", completed.stdout)

    def test_usage_errors_exit_2(self):
        self.assertEqual(run_cli().returncode, 2)
        self.assertEqual(run_cli("bogus").returncode, 2)
        self.assertEqual(run_cli("sim", "--horizon", "nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
