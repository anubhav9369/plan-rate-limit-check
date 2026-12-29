#!/usr/bin/env python3
"""Check an inspectable agent plan cannot hammer an external service.

Every external step must declare a bounded request rate, retries must
back off, a 429 must have a named handling strategy, and high-risk or
irreversible external calls need a circuit breaker.

Verdicts: BOUNDED (exit 0), REVIEW (1), UNBOUNDED (2), invalid input (3).
Standard library only.
"""
import argparse
import json
import sys

ALLOWED_ON_RATE_LIMITED = {"backoff", "pause", "halt"}
HEADROOM_WARN_FRACTION = 0.8
CONCURRENCY_WARN = 8


def _positive_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def check_plan(plan):
    """Return (verdict, findings); findings are (level, step_id, message)."""
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        raise ValueError("plan must be an object with a 'steps' list")
    findings = []

    for step in plan["steps"]:
        if not isinstance(step, dict) or not step.get("id"):
            raise ValueError("every step needs an 'id'")
        sid = step["id"]
        if not step.get("external"):
            continue  # internal steps cannot rate-limit anyone else

        risk = str(step.get("risk", "low")).lower()
        irreversible = bool(step.get("irreversible"))
        requests = step.get("requests", 1)
        if not _positive_number(requests):
            findings.append(("blocker", sid, "requests must be a positive number"))
            requests = 1

        retry = step.get("retry") or {}
        max_attempts = retry.get("max_attempts", 1)
        if not _positive_number(max_attempts):
            findings.append(("blocker", sid, "retry.max_attempts must be positive"))
            max_attempts = 1
        worst_case = requests * max_attempts

        limit = step.get("rate_limit")
        has_limit = (
            isinstance(limit, dict)
            and _positive_number(limit.get("max_requests"))
            and _positive_number(limit.get("window_seconds"))
        )
        if not has_limit:
            findings.append(("blocker", sid,
                             "external step has no valid rate_limit "
                             "(positive max_requests and window_seconds)"))
        else:
            budget = limit["max_requests"]
            if worst_case > budget:
                findings.append(("blocker", sid,
                                 f"worst-case {worst_case:g} requests "
                                 f"({requests:g} x {max_attempts:g} attempts) exceeds "
                                 f"rate limit {budget:g} per {limit['window_seconds']:g}s"))
            elif worst_case > HEADROOM_WARN_FRACTION * budget:
                findings.append(("warning", sid,
                                 f"worst-case {worst_case:g} requests uses over 80% of "
                                 f"the {budget:g}-request window budget"))

        if max_attempts > 1:
            if not _positive_number(retry.get("backoff_seconds")):
                findings.append(("blocker", sid,
                                 "retries declared with no positive backoff_seconds"))
            elif not retry.get("jitter"):
                findings.append(("warning", sid,
                                 "retries back off without jitter (thundering-herd risk)"))

        strategy = step.get("on_rate_limited")
        if strategy not in ALLOWED_ON_RATE_LIMITED:
            findings.append(("blocker", sid,
                             f"on_rate_limited must be one of {sorted(ALLOWED_ON_RATE_LIMITED)}, "
                             f"got {strategy!r}"))

        breaker = step.get("circuit_breaker")
        has_breaker = (
            isinstance(breaker, dict)
            and _positive_number(breaker.get("failure_threshold"))
            and _positive_number(breaker.get("cooldown_seconds"))
        )
        if (risk == "high" or irreversible) and not has_breaker:
            findings.append(("blocker", sid,
                             "high-risk/irreversible external step has no circuit_breaker "
                             "(positive failure_threshold and cooldown_seconds)"))
        elif risk == "medium" and not has_breaker:
            findings.append(("warning", sid,
                             "medium-risk external step has no circuit breaker"))

        concurrency = step.get("concurrency", 1)
        if _positive_number(concurrency) and concurrency > 1 and not has_limit:
            findings.append(("blocker", sid,
                             f"concurrency {concurrency:g} with no rate limit to bound the burst"))
        elif _positive_number(concurrency) and concurrency > CONCURRENCY_WARN:
            findings.append(("warning", sid,
                             f"concurrency {concurrency:g} is high even with a rate limit"))

    if any(level == "blocker" for level, _, _ in findings):
        verdict = "UNBOUNDED"
    elif findings:
        verdict = "REVIEW"
    else:
        verdict = "BOUNDED"
    return verdict, findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan JSON")
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)
    try:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
        verdict, findings = check_plan(plan)
    except (OSError, ValueError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps({
            "plan_id": plan.get("plan_id"),
            "verdict": verdict,
            "findings": [{"level": l, "step": s, "message": m} for l, s, m in findings],
        }, indent=2))
    else:
        print(f"{plan.get('plan_id', '(unnamed plan)')}: {verdict}")
        for level, sid, message in findings:
            print(f"  [{level}] {sid}: {message}")
        if not findings:
            print("  every external step is rate-bounded")
    return {"BOUNDED": 0, "REVIEW": 1, "UNBOUNDED": 2}[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
