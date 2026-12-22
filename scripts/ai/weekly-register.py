#!/usr/bin/env python3
"""주간 리포트에 체크한 후보를 이슈로 등록한다. 댓글과 본문을 명령으로 실행하지 않는다."""
import json
import os
import re
import subprocess
from pathlib import Path

COMMAND = "@claude 체크한 항목을 이슈로 등록해"
MEMBERS = {"OWNER", "MEMBER", "COLLABORATOR"}
CANDIDATE = re.compile(r"^- \[[xX]\] \*\*(S[1-9]\d*)\*\* `((fix|refactor)\([^)]+\): [^`\n]+)`.*$")


def allowed(issue, comment):
    author = issue["user"]
    return ("pull_request" not in issue and author["login"] == "github-actions[bot]"
            and author["type"] == "Bot" and any(label["name"] == "report: weekly" for label in issue["labels"])
            and re.fullmatch(r"\[주간 리포트\] \d{4}-\d{2}-\d{2}", issue["title"]) is not None
            and comment["author_association"] in MEMBERS
            and comment["body"].strip() == COMMAND)


def trusted(issue):
    """중복 검사에 쓸 이슈인지 본다. 라벨은 지워질 수 있으므로 작성자도 확인한다.

    공개 저장소라 외부인이 같은 제목이나 마커로 만든 이슈까지 믿으면 등록이 막힐 수 있다.
    """
    author = issue["user"] or {}
    return ("pull_request" not in issue
            and (issue["author_association"] in MEMBERS
                 or (author.get("login") == "github-actions[bot]" and author.get("type") == "Bot")
                 or any(label["name"] == "source: scan" for label in issue["labels"])))


def selected(body):
    items = {}
    active = False
    current = None
    for line in body.splitlines():
        if line.startswith("#"):
            active = line.strip() == "### 이슈 후보"
            current = None
        if not active:
            continue
        if line.startswith("- ["):
            current = None
            if line.startswith("- [ ]"):
                continue
            match = CANDIDATE.fullmatch(line)
            if not match or match[1] in items:
                raise ValueError("후보 형식이나 번호가 잘못되었다.")
            current = match[1]
            items[current] = (match[2], "type: bug" if match[3] == "fix" else "type: refactor", [line[6:]])
        elif current and line.startswith("  "):
            items[current][2].append(line)
    if len(items) > 10:
        raise ValueError("주간 등록 한도는 10건이다.")
    return items


def register(issue, existing, create):
    result = []
    for key, (title, label, lines) in selected(issue["body"]).items():
        marker = f"<!-- weekly:{issue['number']}:{key} -->"
        number = next((item["number"] for item in existing if marker in (item.get("body") or "")), None)
        if number is None:
            number = next((item["number"] for item in existing
                           if item.get("state") == "open" and item["title"] == title), None)
        if number is None:
            body = f"주간 리포트 #{issue['number']}에서 선택한 항목입니다.\n\n" + "\n".join(lines)
            number = create(title, body + "\n\n" + marker, [label, "source: scan"])
            existing.append(dict(number=number, title=title, state="open", body=marker))
        result.append(f"{key} → #{number}")
    return "\n".join(result) or "체크한 후보가 없어 등록하지 않았습니다."


def api(path, data=None):
    args = ["gh", "api", "repos/" + os.environ["GITHUB_REPOSITORY"] + "/" + path]
    if data is not None:
        args += ["--input", "-"]
    result = subprocess.run(args, input=json.dumps(data) if data is not None else None,
                            stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(result.stdout)


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    issue = event["issue"]
    if not allowed(issue, event["comment"]):
        raise SystemExit("주간 등록 요청 조건이 맞지 않는다.")
    # 대기 중에 체크 목록이 바뀌면 변경된 내용을 자동 승인하지 않는다.
    path = f"issues/{issue['number']}"
    latest = api(path)
    if not allowed(latest, event["comment"]) or latest["body"] != issue["body"] or latest["state"] != "open":
        raise SystemExit("리포트가 변경되었거나 닫혔다. 선택 항목을 확인하고 다시 요청한다.")
    existing = []
    page = 1
    while True:
        batch = api(f"issues?state=all&per_page=100&page={page}")
        existing.extend(item for item in batch if trusted(item))
        if len(batch) < 100:
            break
        page += 1

    def create(title, body, labels):
        return api("issues", {"title": title, "body": body, "labels": labels})["number"]

    api(path + "/comments", {"body": register(issue, existing, create)})


if __name__ == "__main__":
    main()
