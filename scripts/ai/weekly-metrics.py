#!/usr/bin/env python3
"""주간 지표를 모아 마크다운으로 출력한다(plan.md 11장).

    python3 scripts/ai/weekly-metrics.py                         # 어제까지 7일(양 끝 포함)
    python3 scripts/ai/weekly-metrics.py --since 2026-11-13 --until 2026-11-20
    python3 scripts/ai/weekly-metrics.py --coverage              # JaCoCo 리포트가 있으면 커버리지 포함

모으는 값:
- 기간 안에 dev로 머지된 PR: 트랙별 수, AI PR 머지와 리뷰 및 검증 지표, 변경 줄 수 중앙값, 리드타임(PR 생성부터 머지까지) 중앙값,
  연결 이슈의 유입 경로(개인 요청, 정기 스캔)
- 이슈: 기간 안에 새로 열린 이슈, 열린 이슈 잔량(트랙별)
- 동결된 계층 위반 수(`archunit_store`)
- 커버리지(`--coverage`, 테스트를 먼저 실행해야 한다)

"AI PR"은 `ai: generated` 라벨이 붙은 PR이다. 무수정 머지는 추가 커밋이나 변경 요청 없이 머지한 경우다.
그중 머지 시점까지 승인 리뷰가 있는 경우만 무수정 승인으로 센다. 커밋 시각(committedDate)을 사용하므로
PR을 연 뒤 rebase하면 수정으로 센다. 검증 상태는 PR 본문에 작성한 한 줄로 집계한다.
사용량(토큰)은 gh로 알 수 없어 넣지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import importlib.util
import json
import os
import re
import statistics
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
AI_LABEL = "ai: generated"
REPORT_LABEL = "report: weekly"   # 자동 생성되는 주간 리포트 이슈는 이슈 지표에서 뺀다
TRACKS = [  # (라벨, 표시 이름) 표시 순서
    ("type: refactor", "리팩토링"),
    ("type: bug", "버그 수정"),
    ("type: feature", "기능 개발"),
    ("type: research", "조사/문서"),
    ("type: infra", "인프라/배포"),
    ("type: perf", "성능"),
    ("area: ai-system", "AI 체계"),
]
UNCLASSIFIED = "미분류"
SOURCES = [("source: ad-hoc", "개인 요청"), ("source: scan", "정기 스캔")]
SERVICES = ["user-service", "product-service", "order-service"]


# ---------- 순수 함수(테스트 대상) ----------

def parse_time(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def track_of(labels: list[str]) -> str:
    for label, name in TRACKS:
        if label in labels:
            return name
    return UNCLASSIFIED


def source_of(labels: list[str]) -> str | None:
    for label, name in SOURCES:
        if label in labels:
            return name
    return None


def cell(text: str) -> str:
    """마크다운 표 셀에 넣을 수 있게 파이프와 줄바꿈을 정리한다."""
    return " ".join(str(text).split()).replace("|", "\\|")


def same_repo_refs(pr: dict, repo: str) -> list[dict]:
    """PR이 닫는 이슈 중 같은 저장소의 이슈만 남긴다(다른 저장소 이슈 번호를 이 저장소에서 찾지 않도록)."""
    owner, name = repo.split("/", 1)
    refs = []
    for ref in pr.get("closingIssuesReferences", []):
        r = ref.get("repository") or {}
        if r and (r.get("name"), (r.get("owner") or {}).get("login")) != (name, owner):
            continue
        refs.append(ref)
    return refs


def without_reports(issues: list[dict]) -> list[dict]:
    return [i for i in issues if REPORT_LABEL not in [l["name"] for l in i.get("labels", [])]]


def commits_after_open(pr: dict) -> int:
    opened = parse_time(pr["createdAt"])
    return sum(1 for c in pr.get("commits", []) if parse_time(c["committedDate"]) > opened)


def review_states(pr: dict) -> list[str]:
    """머지 시점까지 제출된 GitHub 리뷰만 집계한다. 일반 댓글과 철회된 리뷰는 제외한다."""
    merged = parse_time(pr["mergedAt"])
    return [r["state"] for r in pr.get("reviews", [])
            if r.get("state") in ("APPROVED", "COMMENTED", "CHANGES_REQUESTED")
            and (not r.get("submittedAt") or parse_time(r["submittedAt"]) <= merged)]


def changes_requested(pr: dict) -> int:
    return review_states(pr).count("CHANGES_REQUESTED")


def verification_status(pr: dict) -> str:
    """상태를 한 줄에 한 번만 명시한 PR을 검증 생략률의 분모에 포함한다."""
    prefix = "검증 상태 = "
    values = [line[len(prefix):] for line in (pr.get("body") or "").splitlines() if line.startswith(prefix)]
    if len(values) == 1 and values[0] in ("완료", "생략", "검증 불가"):
        return values[0]
    return "미확인"


def is_unmodified(pr: dict) -> bool:
    return commits_after_open(pr) == 0 and changes_requested(pr) == 0


def lead_hours(pr: dict) -> float:
    return (parse_time(pr["mergedAt"]) - parse_time(pr["createdAt"])).total_seconds() / 3600


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def fmt_hours(hours: float | None) -> str:
    if hours is None:
        return "-"
    if hours < 48:
        return f"{hours:.1f}시간"
    return f"{hours / 24:.1f}일"


def fmt_num(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def frozen_violations(store_dir: str) -> tuple[int, int]:
    """동결 저장소의 (위반 클래스 수, 위반 의존 수). 내부 클래스는 따로 센다(metrics.md 기준선과 같은 방식)."""
    classes, lines = set(), 0
    for path in glob.glob(os.path.join(store_dir, "*-*")):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                lines += 1
                m = re.match(r"(\w+) <([^>(]+)", line)
                if not m:
                    continue
                kind, name = m.group(1), m.group(2)
                classes.add(name if kind == "Class" else name.rsplit(".", 1)[0])
    return len(classes), lines


def summarize_prs(prs: list[dict], issue_labels: dict[int, list[str]]) -> list[dict]:
    """트랙별 요약 행. 표시 순서는 TRACKS, 미분류는 마지막."""
    order = [name for _, name in TRACKS] + [UNCLASSIFIED]
    rows = {}
    for pr in prs:
        labels = [l["name"] for l in pr.get("labels", [])]
        row = rows.setdefault(track_of(labels), {
            "prs": 0, "ai": 0, "ai_unmodified": 0, "ai_unmodified_approved": 0, "ai_reviewed": 0,
            "verification": {"완료": 0, "생략": 0, "검증 불가": 0, "미확인": 0},
            "lines": [], "hours": [], "sources": {},
        })
        row["prs"] += 1
        if AI_LABEL in labels:
            row["ai"] += 1
            states = review_states(pr)
            unmodified = is_unmodified(pr)
            row["ai_unmodified"] += unmodified
            row["ai_unmodified_approved"] += unmodified and "APPROVED" in states
            row["ai_reviewed"] += bool(states)
            row["verification"][verification_status(pr)] += 1
        row["lines"].append(pr["additions"] + pr["deletions"])
        row["hours"].append(lead_hours(pr))
        linked = [n["number"] for n in pr.get("closingIssuesReferences", [])]
        source = next((s for n in linked if (s := source_of(issue_labels.get(n, [])))), None)
        key = source or ("이슈 연결" if linked else "이슈 없음")
        row["sources"][key] = row["sources"].get(key, 0) + 1
    return [dict(track=name, **rows[name]) for name in order if name in rows]


# ---------- 수집 ----------

def gh_json(args: list[str]):
    out = subprocess.run(["gh", *args], capture_output=True, text=True, cwd=ROOT)
    if out.returncode != 0:
        raise SystemExit(f"gh 실행 실패: gh {' '.join(args)}\n{out.stderr.strip()}")
    return json.loads(out.stdout or "null")


def origin_repo() -> str:
    url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    return re.sub(r"(git@github\.com:|https://github\.com/)", "", url).removesuffix(".git")


def fetch(repo: str, base: str, since: str, until: str):
    period = f"{since}..{until}"
    prs = gh_json(["pr", "list", "--repo", repo, "--state", "merged", "--base", base, "--limit", "200",
                   "--search", f"merged:{period}",
                   "--json", "number,title,url,labels,additions,deletions,createdAt,mergedAt,closingIssuesReferences"])
    for pr in prs:  # 커밋과 리뷰는 목록 조회에 넣으면 GraphQL 노드 한도를 넘어서 PR마다 따로 조회한다
        pr.update(gh_json(["pr", "view", str(pr["number"]), "--repo", repo, "--json", "commits,reviews,body"]))
        pr["closingIssuesReferences"] = same_repo_refs(pr, repo)
    opened = without_reports(gh_json(["issue", "list", "--repo", repo, "--state", "all", "--limit", "200",
                                      "--search", f"created:{period}", "--json", "number,title,labels,state"]))
    backlog = without_reports(gh_json(["issue", "list", "--repo", repo, "--state", "open", "--limit", "500",
                                       "--json", "number,labels"]))
    linked = {n["number"] for pr in prs for n in pr["closingIssuesReferences"]}
    known = {i["number"]: [l["name"] for l in i["labels"]] for i in opened + backlog}
    for number in sorted(linked - known.keys()):
        out = subprocess.run(["gh", "issue", "view", str(number), "--repo", repo, "--json", "labels"],
                             capture_output=True, text=True, cwd=ROOT)
        # 지워졌거나 볼 수 없는 이슈 하나 때문에 전체 수집을 멈추지 않는다(유입 경로는 "이슈 연결"로 남는다)
        known[number] = [l["name"] for l in json.loads(out.stdout)["labels"]] if out.returncode == 0 else []
    return prs, opened, backlog, known


def coverage_rows() -> list[tuple[str, str, str, int]]:
    spec = importlib.util.spec_from_file_location("coverage_summary", os.path.join(ROOT, "scripts/ai/coverage-summary.py"))
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    import xml.etree.ElementTree as ET
    rows = []
    for path in sorted(glob.glob(os.path.join(ROOT, "**/build/reports/jacoco/test/jacocoTestReport.xml"), recursive=True)):
        module = os.path.relpath(path, ROOT).split("/build/")[0]
        c = cov.counters(ET.parse(path).getroot())
        line = c.get("LINE")
        rows.append((module, cov.fmt(cov.pct(line)), cov.fmt(cov.pct(c.get("BRANCH"))), sum(line) if line else 0))
    return rows


# ---------- 출력 ----------

def render(since: str, until: str, prs, opened, backlog, issue_labels, with_coverage: bool) -> str:
    out = [f"## 주간 지표({since} ~ {until})", ""]

    out += ["### 머지된 PR(트랙별)", ""]
    rows = summarize_prs(prs, issue_labels)
    if rows:
        out += ["| 트랙 | PR | AI PR | 변경 줄 중앙값 | 리드타임 중앙값 | 유입 경로 |",
                "|---|---:|---:|---:|---:|---|"]
        for r in rows:
            sources = ", ".join(f"{k} {v}" for k, v in sorted(r["sources"].items()))
            out.append(f"| {r['track']} | {r['prs']} | {r['ai']} | {fmt_num(median(r['lines']))} "
                       f"| {fmt_hours(median(r['hours']))} | {sources} |")
        all_lines = [p["additions"] + p["deletions"] for p in prs]
        out += ["", f"전체 {len(prs)}건, 변경 줄 중앙값 {fmt_num(median(all_lines))}."]
        ai_rows = [r for r in rows if r["ai"]]
        if ai_rows:
            out += ["", "### AI PR 리뷰와 검증", "",
                    "| 트랙 | 무수정 머지율 | 무수정 승인율 | 리뷰 수행률 | 검증 생략률 | 검증 불가 건수 | 미확인 건수 |",
                    "|---|---:|---:|---:|---:|---:|---:|"]
            for r in ai_rows:
                ai = r["ai"]
                checks = r["verification"]
                known = ai - checks["미확인"]
                skipped = f"{checks['생략']}/{known}" if known else "-"
                out.append(f"| {r['track']} | {r['ai_unmodified']}/{ai} | {r['ai_unmodified_approved']}/{ai} "
                           f"| {r['ai_reviewed']}/{ai} | {skipped} | {checks['검증 불가']} | {checks['미확인']} |")
            out += ["", "무수정 승인에는 머지 전 승인 리뷰가 필요합니다. 검증 생략률은 PR 본문에서 검증 상태를 확인한 건만 집계합니다."]
        out += ["", "### PR별 변경 내역", "", "| PR | 트랙 | AI | 변경 줄 | 리드타임 | PR 생성 후 커밋 | 변경 요청 |",
                "|---|---|:-:|---:|---:|---:|---:|"]
        for p in sorted(prs, key=lambda p: p["number"]):
            labels = [l["name"] for l in p["labels"]]
            out.append(f"| #{p['number']} {cell(p['title'])} | {track_of(labels)} | {'O' if AI_LABEL in labels else ''} "
                       f"| {p['additions'] + p['deletions']} | {fmt_hours(lead_hours(p))} "
                       f"| {commits_after_open(p)} | {changes_requested(p)} |")
    else:
        out.append("기간 안에 머지된 PR이 없다.")

    out += ["", "### 이슈", ""]
    out += ["| 트랙 | 새로 열림 | 그중 정기 스캔 | 열린 이슈 |", "|---|---:|---:|---:|"]
    names = [name for _, name in TRACKS] + [UNCLASSIFIED]
    for name in names:
        new = [i for i in opened if track_of([l["name"] for l in i["labels"]]) == name]
        scan = [i for i in new if source_of([l["name"] for l in i["labels"]]) == "정기 스캔"]
        still = [i for i in backlog if track_of([l["name"] for l in i["labels"]]) == name]
        if new or still:
            out.append(f"| {name} | {len(new)} | {len(scan)} | {len(still)} |")
    approved = sum(1 for i in backlog if "spec: approved" in [l["name"] for l in i["labels"]])
    out += ["", f"승인된 스펙 중 열린 이슈: {approved}건."]

    out += ["", "### 동결된 계층 위반", "", "| 서비스 | 클래스 | 의존 |", "|---|---:|---:|"]
    total_c = total_d = 0
    for service in SERVICES:
        c, d = frozen_violations(os.path.join(ROOT, "apps", service, "src/test/resources/archunit_store"))
        total_c, total_d = total_c + c, total_d + d
        out.append(f"| `{service}` | {c} | {d} |")
    out.append(f"| **합계** | **{total_c}** | **{total_d}** |")

    if with_coverage:
        out += ["", "### 커버리지", ""]
        rows = coverage_rows()
        if rows:
            out += ["| 모듈 | 라인 | 분기 | 라인 수 |", "|---|---:|---:|---:|"]
            out += [f"| `{m}` | {l} | {b} | {n} |" for m, l, b, n in rows]
        else:
            out.append("JaCoCo 리포트가 없다(테스트를 먼저 실행한다).")
    return "\n".join(out) + "\n"


def main() -> int:
    yesterday = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
    parser = argparse.ArgumentParser(description="주간 지표 수집")
    parser.add_argument("--since", help="시작일(YYYY-MM-DD, 포함). 기본: 종료일 6일 전(7일 기간)")
    parser.add_argument("--until", help="종료일(YYYY-MM-DD, 포함). 기본: 어제(UTC)")
    parser.add_argument("--repo", help="owner/repo. 기본: origin 원격")
    parser.add_argument("--base", default="dev")
    parser.add_argument("--coverage", action="store_true", help="JaCoCo 리포트로 커버리지 표 추가")
    args = parser.parse_args()

    try:
        until = dt.date.fromisoformat(args.until) if args.until else yesterday
        since = dt.date.fromisoformat(args.since) if args.since else until - dt.timedelta(days=6)
    except ValueError as e:
        print(f"날짜 형식 오류: {e}", file=sys.stderr)
        return 2
    if since > until:
        print(f"시작일이 종료일보다 늦다: {since} > {until}", file=sys.stderr)
        return 2
    repo = args.repo or origin_repo()
    prs, opened, backlog, issue_labels = fetch(repo, args.base, since.isoformat(), until.isoformat())
    print(render(since.isoformat(), until.isoformat(), prs, opened, backlog, issue_labels, args.coverage), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
