# Clockwork Protocol

Deterministic tick scheduling as clockwork: an escapement releases one tick at
a time, gear ratios set task frequencies, a mainspring energy budget limits
total work between windings, and jewel bearings protect priority tasks from
being starved when energy runs low.

**Live demo:** https://geltraxgt.github.io/clockwork-protocol/
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Demo](docs/screenshots/demo.png)
![Gears and escapement](docs/screenshots/gears.gif)

## How it works

- **Escapement** — time advances one tick at a time; due tasks are released
  exactly on their tick, jewel tasks first, then by name. No wall clock, no
  randomness in the clockwork policy: same tasks, same schedule, every run.
- **Gear ratios** — each task's integer `period` is its gear: period 5 runs
  every fifth tick, offset by `phase`.
- **Mainspring** — running a task spends `cost` energy. The spring starts
  full, winding refills it every `wind_interval` ticks. A due task that
  cannot afford to run is deferred tick by tick (jitter grows, deferrals are
  counted) rather than dropped silently.
- **Jewel bearings** — jewel tasks are considered first each tick, so under
  energy pressure they are starved last.

Baselines modelled for comparison: a hashed **timer wheel** (deterministic
slot delay 0–3 ticks) and a **cron poller** (due tasks wait for the next poll
multiple). Neither has an energy budget — that asymmetry is the point, and
the honest cost below.

## Benchmark (real run, `bench/results.json`, seeds 1/42/1337 averaged, horizon 1000)

| scenario | clockwork | timer wheel | cron |
|---|---|---|---|
| ample energy | **503/503, jitter 0** | 503/503, jitter 1.49 | 501/503, jitter 2.54 |
| many tasks (50) | **8705/8705, jitter 0** | 8695.7/8705, jitter 1.50 | 8628/8705, jitter 4.52 |
| mixed periods | **2470/2470, jitter 0** | 2466.3/2470, jitter 1.48 | 2445/2470, jitter 4.60 |
| tight energy | 129/503, jitter 166.3, fairness 0.441 | **503/503, jitter 1.49** | 501/503, jitter 2.54 |

## Honest reading

- **Zero jitter is by construction, not magic.** When the mainspring can pay,
  an escapement that releases exactly on tick has nothing to be late for. The
  interesting question is what happens when it cannot pay.
- **Tight energy is a cliff, not a slope.** With capacity 30 per 100 ticks
  against demand of ~86, clockwork completes 129/503 runs, fairness collapses
  to 0.441, and deferred work piles up (178,982 tick-waits). The baselines,
  having no energy budget, sail on. An energy budget you undersize is worse
  than no budget — it converts overload into starvation with perfect manners.
- **Integer periods only.** A task that wants every 2.5 ticks must pick 2 or 3
  (or phase-dither, unmodelled). Real schedulers accept arbitrary intervals.
- **Tick overhead is unmodelled.** Releasing one tick at a time costs whatever
  your tick loop costs; at very fine ticks that dominates. Timer wheels exist
  precisely to make idle time cheap.
- Simulation only: modelled baselines with chosen constants, no real timer,
  OS, or network measured. Numbers measure the mechanism, not a deployment.

## Run it

```bash
./bin/clockwork sim     # policy comparison on the default workload
./bin/clockwork bench   # regenerate bench/results.json
./bin/clockwork demo    # small deterministic demonstration
python3 -m unittest discover -s tests -v
```

Python 3.10+ stdlib only. MIT licence.
