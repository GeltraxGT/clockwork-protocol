import json
import unittest

from clockwork import (
    POLICIES,
    TIMER_WHEEL_MAX_DELAY,
    Task,
    compare_policies,
    default_tasks,
    run_schedule,
)
from clockwork.core import Task as CoreTask
from clockwork.sim import default_tasks as sim_default_tasks
from clockwork.sim import run_schedule as sim_run_schedule


class TaskValidationTest(unittest.TestCase):
    def test_defaults(self):
        task = Task("tick", period=4, cost=2)
        self.assertFalse(task.jewel)
        self.assertEqual(task.phase, 0)

    def test_invalid_period(self):
        for period in (0, -1, 1.5, "4", True):
            with self.subTest(period=period):
                with self.assertRaises(ValueError):
                    Task("tick", period=period, cost=1)

    def test_invalid_cost(self):
        for cost in (0, -3, 0.5, None, False):
            with self.subTest(cost=cost):
                with self.assertRaises(ValueError):
                    Task("tick", period=4, cost=cost)

    def test_invalid_phase(self):
        for phase in (-1, 4, 5, 1.5):
            with self.subTest(phase=phase):
                with self.assertRaises(ValueError):
                    Task("tick", period=4, cost=1, phase=phase)

    def test_phase_at_period_minus_one_is_valid(self):
        self.assertEqual(Task("tick", 4, 1, phase=3).phase, 3)

    def test_invalid_name_and_jewel(self):
        with self.assertRaises(ValueError):
            Task("", period=4, cost=1)
        with self.assertRaises(ValueError):
            Task(None, period=4, cost=1)
        with self.assertRaises(ValueError):
            Task("tick", period=4, cost=1, jewel="yes")


class RunScheduleValidationTest(unittest.TestCase):
    def setUp(self):
        self.tasks = [Task("a", period=2, cost=1)]

    def test_unknown_policy(self):
        with self.assertRaises(ValueError):
            run_schedule("round_robin", self.tasks, horizon=10)

    def test_invalid_horizon(self):
        for horizon in (-1, 1.5, "10"):
            with self.subTest(horizon=horizon):
                with self.assertRaises(ValueError):
                    run_schedule("clockwork", self.tasks, horizon=horizon)

    def test_invalid_energy_and_intervals(self):
        with self.assertRaises(ValueError):
            run_schedule("clockwork", self.tasks, 10, energy_capacity=-1)
        with self.assertRaises(ValueError):
            run_schedule("clockwork", self.tasks, 10, wind_interval=0)
        with self.assertRaises(ValueError):
            run_schedule("cron", self.tasks, 10, poll_interval=0)

    def test_duplicate_names_rejected(self):
        tasks = [Task("a", 2, 1), Task("a", 3, 1)]
        with self.assertRaises(ValueError):
            run_schedule("clockwork", tasks, horizon=10)

    def test_non_task_rejected(self):
        with self.assertRaises(ValueError):
            run_schedule("clockwork", [("a", 2, 1)], horizon=10)


class ClockworkTest(unittest.TestCase):
    def test_exact_on_tick_release_with_ample_energy(self):
        tasks = [
            Task("fast", period=2, cost=1),
            Task("slow", period=5, cost=3, jewel=True, phase=1),
        ]
        result = run_schedule(
            "clockwork", tasks, horizon=20,
            energy_capacity=1000, wind_interval=1000,
        )
        self.assertEqual(result["runs"], {"fast": 10, "slow": 4})
        self.assertEqual(result["expected"], {"fast": 10, "slow": 4})
        self.assertEqual(result["missed"], 0)
        self.assertEqual(result["deferred"], 0)
        self.assertEqual(result["jitter_mean"], 0.0)
        self.assertEqual(result["jitter_p95"], 0.0)
        self.assertEqual(result["jitter_max"], 0.0)
        self.assertEqual(result["fairness"], 1.0)
        self.assertEqual(result["energy_used"], 10 * 1 + 4 * 3)
        self.assertEqual(result["windings"], 0)

    def test_gear_ratios_and_phase_counts(self):
        tasks = [
            Task("every_tick", period=1, cost=1),
            Task("every_two", period=2, cost=1),
            Task("every_five_late", period=5, cost=1, phase=4),
        ]
        result = run_schedule(
            "clockwork", tasks, horizon=10, energy_capacity=1000,
        )
        # Due ticks: 0-9; 0,2,4,6,8; 4,9.
        self.assertEqual(
            result["expected"],
            {"every_tick": 10, "every_two": 5, "every_five_late": 2},
        )
        self.assertEqual(result["runs"], result["expected"])

    def test_energy_deferral_until_winding(self):
        # Both due at tick 0; capacity 5 only covers one cost-3 task.
        # "a" wins by name order, "b" waits for the winding at tick 10.
        tasks = [Task("a", period=100, cost=3), Task("b", period=100, cost=3)]
        result = run_schedule(
            "clockwork", tasks, horizon=20,
            energy_capacity=5, wind_interval=10,
        )
        self.assertEqual(result["runs"], {"a": 1, "b": 1})
        self.assertEqual(result["missed"], 0)
        # b deferred on ticks 0..9, then ran at tick 10 (jitter 10).
        self.assertEqual(result["deferred"], 10)
        self.assertEqual(result["jitter_max"], 10.0)
        self.assertEqual(result["jitter_mean"], 5.0)
        self.assertEqual(result["windings"], 1)
        self.assertEqual(result["energy_used"], 6)

    def test_jewel_tasks_are_starved_last(self):
        # Capacity covers exactly one of the two cost-5 tasks per winding.
        # The jewel task is considered first at every release, including
        # against the older deferred plain instance at tick 10.
        tasks = [
            Task("plain", period=10, cost=5),
            Task("jewel", period=10, cost=5, jewel=True),
        ]
        result = run_schedule(
            "clockwork", tasks, horizon=20,
            energy_capacity=5, wind_interval=10,
        )
        self.assertEqual(result["runs"], {"plain": 0, "jewel": 2})
        self.assertEqual(result["expected"], {"plain": 2, "jewel": 2})
        self.assertEqual(result["missed"], 2)
        self.assertEqual(result["jitter_max"], 0.0)
        # plain's first instance waits ticks 0..19 (20 deferrals) and its
        # second waits ticks 10..19 (10 deferrals).
        self.assertEqual(result["deferred"], 30)
        self.assertEqual(result["energy_used"], 10)

    def test_cheaper_task_runs_while_expensive_waits(self):
        # No head-of-line blocking: after a_first spends 4 of 5 energy,
        # b_expensive (cost 5) cannot run but c_cheap (cost 1) can.
        tasks = [
            Task("a_first", period=100, cost=4),
            Task("b_expensive", period=100, cost=5),
            Task("c_cheap", period=100, cost=1),
        ]
        result = run_schedule(
            "clockwork", tasks, horizon=5,
            energy_capacity=5, wind_interval=100,
        )
        self.assertEqual(
            result["runs"],
            {"a_first": 1, "b_expensive": 0, "c_cheap": 1},
        )
        self.assertEqual(result["missed"], 1)
        self.assertEqual(result["deferred"], 5)
        self.assertEqual(result["energy_used"], 5)

    def test_winding_refills_and_counts(self):
        tasks = [Task("a", period=1, cost=1)]
        result = run_schedule(
            "clockwork", tasks, horizon=51,
            energy_capacity=10, wind_interval=10,
        )
        # Windings at ticks 10, 20, 30, 40, 50 refill 10 energy each, so
        # every tick's run is covered: 51 runs, none missed or deferred.
        self.assertEqual(result["windings"], 5)
        self.assertEqual(result["runs"], {"a": 51})
        self.assertEqual(result["missed"], 0)
        self.assertEqual(result["deferred"], 0)
        self.assertEqual(result["energy_used"], 51)

    def test_no_winding_at_horizon_edge(self):
        tasks = [Task("a", period=1, cost=1)]
        result = run_schedule(
            "clockwork", tasks, horizon=10,
            energy_capacity=100, wind_interval=10,
        )
        self.assertEqual(result["windings"], 0)

    def test_energy_never_overspent(self):
        result = run_schedule(
            "clockwork", default_tasks(), horizon=500,
            energy_capacity=7, wind_interval=13,
        )
        self.assertLessEqual(
            result["energy_used"], 7 * (result["windings"] + 1)
        )
        self.assertEqual(
            result["missed"],
            sum(result["expected"].values()) - sum(result["runs"].values()),
        )

    def test_zero_energy_runs_nothing(self):
        tasks = [Task("a", period=2, cost=1), Task("b", period=3, cost=1)]
        result = run_schedule(
            "clockwork", tasks, horizon=6,
            energy_capacity=0, wind_interval=100,
        )
        self.assertEqual(result["runs"], {"a": 0, "b": 0})
        self.assertEqual(result["missed"], 5)
        self.assertEqual(result["fairness"], 0.0)
        self.assertEqual(result["jitter_mean"], 0.0)
        self.assertEqual(result["energy_used"], 0)

    def test_cost_above_capacity_never_runs(self):
        tasks = [Task("huge", period=5, cost=11)]
        result = run_schedule(
            "clockwork", tasks, horizon=20,
            energy_capacity=10, wind_interval=5,
        )
        self.assertEqual(result["runs"], {"huge": 0})
        self.assertEqual(result["missed"], 4)
        self.assertGreater(result["deferred"], 0)


class CronTest(unittest.TestCase):
    def test_quantization_delay(self):
        # Due 1,8,15,22,29,36,43 with poll 10 -> run 10,10,20,30,30,40,
        # and 50 which is outside the horizon (missed).
        tasks = [Task("job", period=7, cost=1, phase=1)]
        result = run_schedule("cron", tasks, horizon=50, poll_interval=10)
        self.assertEqual(result["expected"], {"job": 7})
        self.assertEqual(result["runs"], {"job": 6})
        self.assertEqual(result["missed"], 1)
        # Jitters 9,2,5,8,1,4.
        self.assertAlmostEqual(result["jitter_mean"], 29 / 6)
        self.assertEqual(result["jitter_p95"], 9.0)
        self.assertEqual(result["jitter_max"], 9.0)
        self.assertEqual(result["deferred"], 0)
        self.assertEqual(result["energy_used"], 0)
        self.assertEqual(result["windings"], 0)

    def test_due_on_poll_tick_runs_on_tick(self):
        tasks = [Task("job", period=10, cost=1)]
        result = run_schedule("cron", tasks, horizon=30, poll_interval=10)
        self.assertEqual(result["runs"], {"job": 3})
        self.assertEqual(result["jitter_max"], 0.0)
        self.assertEqual(result["missed"], 0)

    def test_cron_ignores_energy(self):
        tasks = [Task("job", period=3, cost=100)]
        result = run_schedule(
            "cron", tasks, horizon=10, poll_interval=1,
            energy_capacity=0,
        )
        self.assertEqual(result["runs"], {"job": 4})
        self.assertEqual(result["jitter_max"], 0.0)


class TimerWheelTest(unittest.TestCase):
    def test_delay_bounded_and_accounted(self):
        tasks = default_tasks()
        result = run_schedule("timer_wheel", tasks, horizon=200, seed=42)
        self.assertLessEqual(result["jitter_max"], TIMER_WHEEL_MAX_DELAY)
        self.assertGreaterEqual(result["jitter_mean"], 0.0)
        self.assertLessEqual(result["jitter_p95"], TIMER_WHEEL_MAX_DELAY)
        self.assertEqual(
            result["missed"],
            sum(result["expected"].values()) - sum(result["runs"].values()),
        )
        self.assertEqual(result["deferred"], 0)
        self.assertEqual(result["energy_used"], 0)
        self.assertEqual(result["windings"], 0)

    def test_determinism_same_seed(self):
        tasks = default_tasks()
        first = run_schedule("timer_wheel", tasks, horizon=200, seed=7)
        second = run_schedule("timer_wheel", tasks, horizon=200, seed=7)
        self.assertEqual(first, second)

    def test_seed_changes_hash_slots(self):
        tasks = [Task("job", period=1, cost=1)]
        outcomes = {
            json.dumps(
                run_schedule("timer_wheel", tasks, horizon=100, seed=seed),
                sort_keys=True,
            )
            for seed in range(10)
        }
        self.assertGreater(len(outcomes), 1)


class GeneralTest(unittest.TestCase):
    def test_determinism_all_policies(self):
        for policy in POLICIES:
            with self.subTest(policy=policy):
                first = run_schedule(policy, default_tasks(), horizon=300)
                second = run_schedule(policy, default_tasks(), horizon=300)
                self.assertEqual(first, second)

    def test_result_shape_and_json_serialisable(self):
        required = {
            "policy", "horizon", "runs", "expected", "missed", "deferred",
            "jitter_mean", "jitter_p95", "jitter_max", "fairness",
            "energy_used", "windings",
        }
        for policy in POLICIES:
            with self.subTest(policy=policy):
                result = run_schedule(policy, default_tasks(), horizon=120)
                self.assertTrue(required.issubset(result.keys()))
                self.assertEqual(result["policy"], policy)
                self.assertEqual(result["horizon"], 120)
                json.dumps(result)  # must not raise
                self.assertGreaterEqual(result["fairness"], 0.0)
                self.assertLessEqual(result["fairness"], 1.0)

    def test_zero_expected_fairness_is_one(self):
        tasks = [Task("later", period=10, cost=1, phase=5)]
        result = run_schedule("clockwork", tasks, horizon=5)
        self.assertEqual(result["expected"], {"later": 0})
        self.assertEqual(result["runs"], {"later": 0})
        self.assertEqual(result["missed"], 0)
        self.assertEqual(result["fairness"], 1.0)
        self.assertEqual(result["jitter_mean"], 0.0)

    def test_empty_workload_and_zero_horizon(self):
        result = run_schedule("clockwork", [], horizon=10)
        self.assertEqual(result["runs"], {})
        self.assertEqual(result["fairness"], 1.0)
        result = run_schedule("cron", default_tasks(), horizon=0)
        self.assertEqual(sum(result["expected"].values()), 0)
        self.assertEqual(result["missed"], 0)

    def test_default_tasks_workload(self):
        tasks = default_tasks()
        self.assertGreaterEqual(len(tasks), 3)
        self.assertTrue(any(task.jewel for task in tasks))
        self.assertGreater(len({task.period for task in tasks}), 1)
        self.assertGreater(len({task.cost for task in tasks}), 1)
        self.assertEqual(len({task.name for task in tasks}), len(tasks))
        # Fresh list each call: mutating one must not affect the next.
        tasks.append(Task("extra", period=1, cost=1))
        self.assertNotIn("extra", [t.name for t in default_tasks()])

    def test_default_clockwork_run_is_on_tick(self):
        # The shipped defaults give the default workload ample energy.
        result = run_schedule("clockwork", default_tasks(), horizon=200)
        self.assertEqual(result["missed"], 0)
        self.assertEqual(result["jitter_max"], 0.0)
        self.assertEqual(result["fairness"], 1.0)

    def test_compare_policies(self):
        results = compare_policies(horizon=100)
        self.assertEqual(list(results.keys()), list(POLICIES))
        for policy, result in results.items():
            self.assertEqual(result["policy"], policy)
        # Clockwork is exact here; the modelled policies pay jitter.
        self.assertEqual(results["clockwork"]["jitter_max"], 0.0)
        self.assertGreater(results["cron"]["jitter_max"], 0.0)

    def test_sim_facade_matches_core(self):
        self.assertIs(sim_run_schedule, run_schedule)
        self.assertEqual(
            [t.name for t in sim_default_tasks()],
            [t.name for t in default_tasks()],
        )
        self.assertIs(CoreTask, Task)


if __name__ == "__main__":
    unittest.main()
