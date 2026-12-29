# plan-rate-limit-check

Check that an inspectable agent plan cannot hammer an external service:
every external step declares a bounded request rate, retries back off
with jitter instead of retrying instantly, a 429 response has a named
handling strategy, and risky external calls sit behind a circuit breaker.

Part of a series of small checks for trustworthy, human-supervised agent
plans (inspectable plans, approval gates, sandboxed and logged execution).

## Plan format

```json
{
  "plan_id": "sync-42",
  "steps": [
    {
      "id": "fetch-pages",
      "action": "fetch paginated results from the API",
      "external": true,
      "risk": "medium",
      "irreversible": false,
      "requests": 40,
      "rate_limit": {"max_requests": 100, "window_seconds": 60},
      "retry": {"max_attempts": 3, "backoff_seconds": 2, "jitter": true},
      "on_rate_limited": "backoff",
      "circuit_breaker": {"failure_threshold": 5, "cooldown_seconds": 60},
      "concurrency": 2
    }
  ]
}
```

## Rules

Blockers (verdict `UNBOUNDED`):

- an external step with no `rate_limit`, or a non-positive
  `max_requests` / `window_seconds`
- worst-case requests — `requests × retry.max_attempts` — exceeding
  `rate_limit.max_requests` in one window
- retries (`max_attempts > 1`) with no positive `backoff_seconds`
- `on_rate_limited` missing, or set to `retry_immediately` / `ignore`
  (allowed: `backoff`, `pause`, `halt`)
- a high-risk or irreversible external step with no `circuit_breaker`
  (positive `failure_threshold` and `cooldown_seconds`)
- `concurrency` above 1 with no rate limit to bound the burst

Warnings (verdict `REVIEW`):

- retries without `jitter: true` (thundering-herd risk)
- worst-case requests using more than 80% of the window budget
- `concurrency` above 8, even with a rate limit
- a medium-risk external step with no circuit breaker

Internal (non-external) steps are skipped — they cannot rate-limit
anyone else.

## Usage

```bash
python3 plan_rate_limit_check.py examples/bounded-plan.json
python3 plan_rate_limit_check.py examples/bounded-plan.json --json
```

Exit codes: `0` BOUNDED, `1` REVIEW, `2` UNBOUNDED, `3` invalid input.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Standard library only.
