# Money saved (`codetwin savings --cost`)

An estimate of what the skipped test time would have cost on CI. It is not a bill: it prices the saved test
minutes at one runner type's per-minute rate. It is always shown next to the observed miss rate, because
skipped tests are only worth the money if they were not needed.

```bash
codetwin savings --cost            # one line of numbers, then the assumptions
codetwin savings --cost --json     # the same under "cost"
```

The web API returns it from `GET /api/savings?cost=true`, and the dashboard overview shows it in the card
*Estimated CI money saved* (live and demo modes; the hosted cloud API does not have it yet).

## How it is computed

- **Saved time** per decision: the full recorded suite time minus the recorded time of the selected tests (the same
  numbers as `codetwin savings`). Decisions whose recorded run is missing are left out and counted.
- **Money**: saved minutes times the price per minute.
- **Per week and per month**: n decisions span n - 1 intervals, so the per-day rate is (n - 1) / n of the total
  divided by the days between the first and last counted decision, times 7 and 30. Decisions without their recorded
  run count neither in the money nor in the window. A window shorter than one day is not scaled (`null`).
- **Miss rate**: `missed` of `labelled` decisions, returned with the money.

Assumptions are returned with every estimate (`cost.assumptions`), including one CI job per decision: with a
matrix of N jobs the real saving is about N times larger.

## Configuration

```toml
[cost]
runner = "linux"              # linux (default), linux-arm, linux-slim, windows, macos, or a key of `rates`
price_per_minute = 0.008      # optional: your own price, overrides the runner's rate
rates = { gpu = 0.07 }        # optional: your own runner types or rates (USD per minute)
```

Default rates are GitHub-hosted standard runners in USD per minute, as published on
[Actions runner pricing](https://docs.github.com/en/billing/reference/actions-runner-pricing) for 1 January
2026: Linux 2-core 0.006, Linux arm64 0.005, Linux 1-core (slim) 0.002, Windows 0.010, macOS 0.062. Prices change;
check that page, or set `price_per_minute` to what you pay (self-hosted runners, enterprise agreements, other CI
providers).

Not done: currencies other than USD, and the cloud API (`/api/v1/projects/.../savings`).
