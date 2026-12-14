#!/usr/bin/env python3
"""k6 시나리오를 여러 번 실행해 중앙값을 내고, 저장된 기준선과 비교해 통과/실패를 판정한다.

판정 기준(기본): p95 응답 시간이 기준선 대비 +10%를 넘거나, 요청 실패율이 기준선 대비 1%p 넘게 오르면 실패.
결과는 이 PC의 환경에 묶인 값이라 커밋하지 않는다(.ai-cache/perf/).

사용법(로컬 스택이 떠 있어야 한다: load-test/scripts/up.sh 또는 scripts/ai/stack-up.sh):
    python3 scripts/ai/perf-compare.py baseline scenarios/product-service/search-products.js
    python3 scripts/ai/perf-compare.py compare  scenarios/product-service/search-products.js [--runs 3] [--tolerance 10]
    python3 scripts/ai/perf-compare.py show     scenarios/product-service/search-products.js

종료 코드: 0 통과(또는 기준선 저장), 1 성능 저하 판정, 2 실행 오류
"""
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
CACHE = os.path.join(ROOT, ".ai-cache", "perf")
COMPOSE = ["docker", "compose", "-f", os.path.join(ROOT, "load-test", "docker-compose.yml")]

LOCAL_URLS = {
    "BASE_URL": "http://gateway:8080",
    "SMOKE_URL": "http://gateway:8080/api/v1/products",
    "EMBED_URL": "http://embedding-service:8000/embed",
    "K6_PROMETHEUS_RW_SERVER_URL": "http://prometheus:9090/api/v1/write",
}


def validate_sample(sample: dict) -> None:
    if not isinstance(sample, dict) or sample.get("k6_exit") != 0:
        raise ValueError("k6 실행이 정상적으로 끝나지 않았다")
    for key in ("p95_ms", "fail_rate", "rps", "count", "p50_ms"):
        value = sample.get(key)
        if key == "p50_ms" and value is None:
            continue
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key} 측정값이 없거나 잘못되었다")
        if key in ("p95_ms", "rps", "count") and value == 0:
            raise ValueError(f"{key} 측정값이 0이다")
    if sample["fail_rate"] > 1 or not float(sample["count"]).is_integer():
        raise ValueError("실패율 또는 요청 수가 올바르지 않다")


def medians(results: list[dict]) -> dict:
    if not isinstance(results, list) or not results:
        raise ValueError("측정 결과가 없다")
    for result in results:
        validate_sample(result)
    values = {key: statistics.median(r[key] for r in results) for key in ("p95_ms", "fail_rate", "rps")}
    p50 = [r["p50_ms"] for r in results if r.get("p50_ms") is not None]
    values["p50_ms"] = statistics.median(p50) if p50 else None
    return values


def read_baseline(path: str, scenario: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        base = json.load(fh)
    if (not isinstance(base, dict) or base.get("scenario") != scenario or not base.get("git")
            or base.get("urls") != LOCAL_URLS or base.get("median") != medians(base.get("runs"))):
        raise ValueError("로컬 대상과 측정값을 확인할 수 없다. 기준선을 다시 측정한다")
    return base


def run_once(scenario: str, index: int) -> dict:
    """k6를 한 번 실행하고 요약 지표를 돌려준다."""
    export_rel = f".perf-summary-{os.getpid()}-{index}.json"   # load-test/ 아래(/scripts로 마운트됨)
    export_host = os.path.join(ROOT, "load-test", export_rel)
    cmd = COMPOSE + ["run", "--rm", "-e", "TARGET=local"]
    for key, url in LOCAL_URLS.items():
        cmd.extend(["-e", f"{key}={url}"])
    cmd.extend(["k6", "run", "--quiet", "--max-redirects", "0", "--summary-export", f"/scripts/{export_rel}", scenario])
    env = dict(os.environ, K6_NETWORK="cc-service-apps_default")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    try:
        if proc.returncode:
            raise RuntimeError(f"k6 실행 실패(종료 코드 {proc.returncode})")
        with open(export_host, encoding="utf-8") as fh:
            summary = json.load(fh)
    except (OSError, json.JSONDecodeError):
        raise RuntimeError("k6 요약을 읽지 못했다")
    finally:
        if os.path.exists(export_host):
            os.remove(export_host)
    m = summary.get("metrics", {})
    dur = m.get("http_req_duration", {})
    failed = m.get("http_req_failed", {})
    reqs = m.get("http_reqs", {})
    return {
        "p95_ms": dur.get("p(95)"),
        "p50_ms": dur.get("med"),
        "fail_rate": failed.get("value", failed.get("rate")),
        "rps": reqs.get("rate"),
        "count": reqs.get("count"),
        "k6_exit": proc.returncode,
    }


def measure(scenario: str, runs: int) -> dict:
    results = []
    for i in range(runs):
        print(f"[perf] {scenario} 실행 {i + 1}/{runs}...", file=sys.stderr)
        sample = run_once(scenario, i)
        validate_sample(sample)
        results.append(sample)
        if i + 1 < runs:
            time.sleep(5)
    return {"scenario": scenario, "urls": LOCAL_URLS, "runs": results, "median": medians(results),
            "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "git": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()}


def baseline_path(scenario: str) -> str:
    return os.path.join(CACHE, scenario.replace("/", "__").removesuffix(".js") + ".baseline.json")


def fmt(v, unit=""):
    return "-" if v is None else (f"{v:.1f}{unit}" if isinstance(v, float) else f"{v}{unit}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["baseline", "compare", "show"])
    parser.add_argument("scenario", help="load-test/ 기준 경로(예: scenarios/product-service/search-products.js)")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--tolerance", type=float, default=10.0, help="p95 허용 증가율(%%)")
    parser.add_argument("--fail-rate-delta", type=float, default=0.01, help="실패율 허용 증가폭(0.01 = 1%%p)")
    args = parser.parse_args()

    if (args.runs < 1 or not math.isfinite(args.tolerance) or args.tolerance < 0
            or not 0 <= args.fail_rate_delta <= 1):
        print("[perf] 반복 횟수 또는 허용 오차가 잘못되었다", file=sys.stderr)
        return 2
    root = Path(ROOT).resolve() / "load-test"
    script = root / args.scenario
    if (not args.scenario.startswith("scenarios/") or not script.is_file() or script.suffix != ".js"
            or script.resolve() != script or not script.is_relative_to(root / "scenarios")):
        print("[perf] load-test/scenarios 아래의 JS 파일을 지정한다", file=sys.stderr)
        return 2
    path = baseline_path(args.scenario)
    try:
        if args.action in ("show", "compare"):
            base = read_baseline(path, args.scenario)
            if args.action == "show":
                print(json.dumps(base, ensure_ascii=False, indent=2))
                return 0
        current = measure(args.scenario, args.runs)
    except (RuntimeError, ValueError, OSError, TypeError, AttributeError, OverflowError) as e:
        print(f"[perf] 검증 불가: {e}", file=sys.stderr)
        return 2

    if args.action == "baseline":
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(current, fh, ensure_ascii=False, indent=2)
        med = current["median"]
        print(f"[perf] 기준선 저장: {path}\n  p95 {fmt(med['p95_ms'], 'ms')}, p50 {fmt(med['p50_ms'], 'ms')}, "
              f"실패율 {fmt(med['fail_rate'])}, rps {fmt(med['rps'])}")
        return 0

    b, c = base["median"], current["median"]
    p95_ok = c["p95_ms"] <= b["p95_ms"] * (1 + args.tolerance / 100)
    fail_ok = c["fail_rate"] <= b["fail_rate"] + args.fail_rate_delta
    change = (c["p95_ms"] / b["p95_ms"] - 1) * 100

    print(f"| 지표(중앙값, {args.runs}회) | 기준선({base['git']}) | 현재({current['git']}) | 판정 |")
    print("|---|---:|---:|---|")
    print(f"| p95 | {fmt(b['p95_ms'], 'ms')} | {fmt(c['p95_ms'], 'ms')} ({fmt(change, '%')}) | "
          f"{'통과' if p95_ok else '실패'}(허용 +{args.tolerance:.0f}%) |")
    print(f"| p50 | {fmt(b['p50_ms'], 'ms')} | {fmt(c['p50_ms'], 'ms')} | 참고 |")
    print(f"| 실패율 | {fmt(b['fail_rate'])} | {fmt(c['fail_rate'])} | {'통과' if fail_ok else '실패'}"
          f"(허용 +{args.fail_rate_delta * 100:.0f}%p) |")
    print(f"| rps | {fmt(b['rps'])} | {fmt(c['rps'])} | 참고 |")
    print(f"개별 실행 p95: 기준선 {[fmt(r['p95_ms']) for r in base['runs']]}, 현재 {[fmt(r['p95_ms']) for r in current['runs']]}")
    return 0 if (p95_ok and fail_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
