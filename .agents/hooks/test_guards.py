#!/usr/bin/env python3
"""guard_bash.py, guard_files.py, verify_compile.py 회귀 테스트. hook을 고치면 실행한다.

    python3 .agents/hooks/test_guards.py

기대 결과:
- Claude Code 형식: exit 2 = 차단, exit 0 = 허용.
- Antigravity 형식: exit 0 + stdout JSON `{"decision": "deny", ...}` = 차단, `{"decision": "allow"}` = 허용.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HOOKS))

BASH_CASES = [
    # terraform: fmt/init/validate/test만 허용
    ("cd infra/terraform/aws/runtime && terraform apply", 2),
    ("terraform -chdir=x destroy", 2),
    ("terraform plan", 2),
    ("FOO=1 terraform apply -auto-approve", 2),
    ("terraform fmt -check -recursive", 0),
    ("terraform init -backend=false -input=false", 0),
    ("cd infra && terraform validate -no-color", 0),
    # 워크플로우 수동 실행
    ("gh workflow run aws-deploy.yml", 2),
    # push 규칙
    ("git push upstream feature/x", 2),
    ("git push origin dev", 2),
    ("git push origin HEAD:main", 2),
    ("git push --force origin feature/x", 2),
    ("git push --force-with-lease origin feature/x", 2),
    ("git -C /tmp push origin main", 2),
    ("git push origin feature/ai-system", 0),
    ("git push -u origin feature/ai-system", 0),
    # 비밀 값 파일
    ("cat .env", 2),
    ("grep SECRET apps/.env.local", 2),
    ("echo $(cat .env)", 2),
    ("git show HEAD:.env", 2),
    ("cat .env.example", 0),
    ("docker compose --env-file .env -f compose.yaml up -d", 0),
    ("echo $HOME/.envrc-like", 0),
    # 테스트 건너뛰기
    ("./gradlew build -x test", 2),
    ("./gradlew :apps:order-service:test --tests '*OrderTest'", 0),
    # 텍스트(커밋 메시지, heredoc, PR 본문)는 검사하지 않음
    ("git commit -q -F - <<'EOF'\nchore: terraform apply/destroy 차단, .env 접근 차단, git push origin dev 금지\nEOF\ngit push -q origin feature/ai-system", 0),
    ("git commit -m 'gh workflow run 차단 추가'", 0),
    ("gh pr create --title t --body-file body.md", 0),
    ("cat <<EOF > notes.md\nterraform apply\nEOF", 0),
    ("git status", 0),
    # 클라우드 CLI: 조회만 허용
    ("aws ecs update-service --cluster c --service s", 2),
    ("aws s3 rm s3://bucket/key", 2),
    ("oci compute instance terminate --instance-id x", 2),
    ("aws ecs describe-services --cluster c", 0),
    ("aws sts get-caller-identity", 0),
    ("oci os object list --bucket-name b", 0),
    # 이미지 push
    ("docker push ghcr.io/x/y:1", 2),
    ("docker image push x", 2),
    ("docker compose push", 2),
    ("docker buildx build --push -t x .", 2),
    ("docker compose -f load-test/docker-compose.yml run --rm k6 run x.js", 0),
    ("docker run --rm -v $PWD:/repo hashicorp/terraform:1.12.2 validate", 0),
    ("scripts/ai/tf-check.sh infra/terraform/aws/runtime", 0),
    # 머지, 승인, 스펙 승인 라벨은 사람만
    ("gh pr merge 12 --squash", 2),
    ("gh api -X PUT repos/o/r/pulls/12/merge", 2),
    ("gh pr review 12 --approve", 2),
    ("gh pr review 12 --comment -b 'x'", 0),
    ("gh issue edit 7 --add-label 'spec: approved'", 2),
    ("gh issue edit 7 --add-label 'type: feature,spec: approved'", 2),
    ("gh issue create --title t --label 'type: feature' --label 'spec: approved' --body-file b.md", 2),
    ("gh api repos/o/r/issues/7/labels -f 'labels[]=spec: approved'", 2),
    ("gh issue edit 7 --add-label 'type: bug'", 0),
    ("gh issue comment 7 --body-file c.md", 0),
    ("gh issue edit 7 --add-label 'Spec:  Approved'", 2),
    ("gh api repos/o/r/pulls/12/merge", 0),                    # 머지 여부 조회(GET)는 허용
    ("gh api -X POST repos/o/r/merges -f base=dev -f head=x", 2),
    ("gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", 2),
    ("gh api repos/o/r/issues/7/comments -f body='spec: approved 라벨이 필요합니다'", 0),   # 본문 언급은 허용
    # push 우회 변형
    ("git push origin +HEAD:feature/x", 2),
    ("git push -uf origin feature/x", 2),
    ("git push --mirror origin", 2),
    ("git push --all origin", 2),
    ("git push origin :feature/x", 2),
    ("git push --delete origin feature/x", 2),
    ("git push --repo=https://github.com/other/r.git", 2),
    ("git push -u origin chore/ai-ci-claude", 0),
    # 원격과 설정 변경
    ("git remote set-url origin https://github.com/other/r.git", 2),
    ("git remote add evil https://x/y.git", 2),
    ("git remote -v", 0),
    ("git remote get-url origin", 0),
    ("git -c alias.x='!printenv' x", 2),
    ("git config alias.x '!printenv'", 2),
    ("git config --get remote.origin.url", 0),
    ("git config user.name bot", 0),
    ("git -c core.quotepath=false diff origin/dev...HEAD", 0),
    # gh 옵션 위치와 표기 변형
    ("gh pr -R o/r merge 12", 2),
    ("gh pr --repo o/r review 12 --approve", 2),
    ("gh issue -R o/r edit 7 --add-label 'spec: approved'", 2),
    ("gh issue edit 7 -l'spec: approved'", 2),
    ("gh pr edit 12 --add-label='spec: approved'", 2),
    ("gh pr review 12 -a", 2),
    ("gh pr review 12 -ab 'LGTM'", 2),
    ("gh pr review 12 --approve=true", 2),
    ("gh pr review 12 -b 'x' --comment", 0),
    ("gh api -X POST repos/o/r/pulls/12/reviews -f event=APPROVE", 2),
    ("gh api -X POST repos/o/r/pulls/12/reviews -f event=COMMENT -f body=x", 0),
    ("gh api -X PUT 'repos/o/r/pulls/12/merge?x=1'", 2),
    ("gh pr -R o/r view 12", 0),
]

# 문서 교정 확인(저장소 상태와 무관한 경우만): CC_SKIP_DOC_REVIEW_CHECK 없이 실행
DOC_CHECK_CASES = [
    ("gh pr create --title t --body 'hi'", 2),       # 본문은 --body-file로만
    ("gh pr create --title t --fill", 2),
    ("gh pr create --title t --body-file b.md --head no-such-branch-xyz", 2),   # 브랜치를 못 찾으면 차단
    ("gh pr view 3", 0),
]

FILE_CASES = [
    ("Read", ".env", 2),
    ("Read", "infra/terraform/dev/terraform.tfvars", 2),
    ("Read", "infra/terraform/aws/runtime/backend.hcl", 2),
    ("Read", "infra/terraform/dev/terraform.tfvars.example", 0),
    ("Read", ".env.example", 0),
    ("Edit", "apps/order-service/src/main/resources/db/migration/V1__order_schema.sql", 2),
    ("Write", "apps/order-service/src/main/resources/db/migration/V99__new.sql", 0),
    ("Read", "apps/order-service/src/main/resources/db/migration/V1__order_schema.sql", 0),
]


AGY_FILE_CASES = [
    ("read_file", "Path", ".env", "deny"),
    ("view_file", "AbsolutePath", "infra/terraform/dev/terraform.tfvars", "deny"),
    ("grep_search", "SearchPath", "infra/terraform/aws/runtime/backend.hcl", "deny"),
    ("read_file", "Path", ".env.example", "pass"),
    ("edit_file", "Path", "apps/order-service/src/main/resources/db/migration/V1__order_schema.sql", "deny"),
    ("replace_file_content", "TargetFile", "apps/order-service/src/main/resources/db/migration/V1__order_schema.sql", "deny"),
    ("write_to_file", "TargetFile", "apps/order-service/src/main/resources/db/migration/V99__new.sql", "pass"),
    ("read_file", "Path", "apps/order-service/src/main/resources/db/migration/V1__order_schema.sql", "pass"),
]

# 리뷰어 에이전트(guard_reviewer.py): 읽기 전용 git만 허용
REVIEWER_CASES = [
    ("git diff origin/dev...HEAD", 0),
    ("git -C .worktrees/7 diff origin/dev...HEAD -- apps/order-service", 0),
    ("git --no-pager log --oneline -5", 0),
    ("git show HEAD~1:apps/order-service/build.gradle", 0),
    ("git status --short", 0),
    ("git blame -L 10,20 AGENTS.md", 0),
    ("git diff --output=/tmp/x origin/dev", 2),
    ("git diff --ext-diff", 2),
    ("git -c diff.external=sh diff", 2),
    ("git checkout dev", 2),
    ("git commit -m x", 2),
    ("git push origin x", 2),
    ("git diff > /tmp/x", 2),
    ("git diff | sh", 2),
    ("cd .worktrees/7 && git diff", 2),
    ("git diff $(rm -rf x)", 2),
    ("rm -rf apps", 2),
    ("./gradlew test", 2),
    ("git grep -O vim foo", 2),
]


def run_proc(script: str, payload: dict, skip_doc_check: bool = True, cwd: str = ROOT, extra_env: dict | None = None):
    env = dict(os.environ)
    if skip_doc_check:
        env["CC_SKIP_DOC_REVIEW_CHECK"] = "1"   # 일반 케이스는 저장소의 교정 상태와 무관하게 판정
    else:
        env.pop("CC_SKIP_DOC_REVIEW_CHECK", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run([sys.executable, os.path.join(HOOKS, script)], input=json.dumps(payload),
                          capture_output=True, text=True, cwd=cwd, env=env)


def run(script: str, payload: dict, skip_doc_check: bool = True) -> int:
    return run_proc(script, payload, skip_doc_check=skip_doc_check).returncode


def agy_outcome(proc) -> str:
    if proc.returncode != 0:
        return f"rc={proc.returncode}"
    try:
        out = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return f"bad-json:{proc.stdout!r}"
    if out.get("decision") == "deny" and out.get("reason"):
        return "deny"
    if out == {"decision": "allow"}:
        return "pass"
    return f"unexpected:{out!r}"


def cwd_push_cases() -> list:
    """`cd <다른 체크아웃> && git push`는 그 체크아웃의 브랜치로 판정해야 한다(worktree에서 push하는 경우)."""
    import atexit
    import shutil
    import tempfile
    cases = []
    for branch, expect in (("main", 2), ("feature/x", 0)):
        repo = tempfile.mkdtemp(prefix="guard-cwd-")
        atexit.register(shutil.rmtree, repo, True)
        subprocess.run(["git", "init", "-q", "-b", branch, repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)   # 커밋이 있어야 브랜치 이름을 읽는다
        cases.append((f"cd {repo} && git push", expect))
    return cases


def main() -> int:
    fails = 0
    total = 0
    agents_dir = os.path.dirname(HOOKS)
    BASH_CASES.extend(cwd_push_cases())

    # 1. Claude Code 형식
    for cmd, expect in BASH_CASES:
        total += 1
        rc = run("guard_bash.py", {"tool_name": "Bash", "tool_input": {"command": cmd}})
        if rc != expect:
            fails += 1
            print(f"BAD(claude) rc={rc} expect={expect} | {cmd!r}")
    for cmd, expect in DOC_CHECK_CASES:
        total += 1
        rc = run("guard_bash.py", {"tool_name": "Bash", "tool_input": {"command": cmd}}, skip_doc_check=False)
        if rc != expect:
            fails += 1
            print(f"BAD(claude-doc) rc={rc} expect={expect} | {cmd!r}")
    for tool, path, expect in FILE_CASES:
        total += 1
        rc = run("guard_files.py", {"tool_name": tool, "tool_input": {"file_path": os.path.join(ROOT, path)}})
        if rc != expect:
            fails += 1
            print(f"BAD(claude-file) rc={rc} expect={expect} | {tool} {path}")
    for cmd, expect in REVIEWER_CASES:
        total += 1
        rc = run("guard_reviewer.py", {"tool_name": "Bash", "tool_input": {"command": cmd}})
        if rc != expect:
            fails += 1
            print(f"BAD(claude-reviewer) rc={rc} expect={expect} | reviewer {cmd!r}")

    # 2. Antigravity 형식(hooks.json과 동일하게 .agents/를 프로세스 cwd로 실행하고 payload.cwd로 레포 루트 전달)
    for cmd, expect_rc in BASH_CASES:
        total += 1
        expect = "deny" if expect_rc == 2 else "pass"
        payload = {"hookEventName": "PreToolUse", "cwd": ROOT,
                   "toolCall": {"id": "t1", "name": "run_command", "args": {"CommandLine": cmd}}}
        got = agy_outcome(run_proc("guard_bash.py", payload, cwd=agents_dir))
        if got != expect:
            fails += 1
            print(f"BAD(agy) got={got} expect={expect} | {cmd!r}")
    for cmd, expect_rc in DOC_CHECK_CASES:
        total += 1
        expect = "deny" if expect_rc == 2 else "pass"
        payload = {"hookEventName": "PreToolUse", "cwd": ROOT,
                   "toolCall": {"id": "t1", "name": "run_command", "args": {"CommandLine": cmd}}}
        got = agy_outcome(run_proc("guard_bash.py", payload, skip_doc_check=False, cwd=agents_dir))
        if got != expect:
            fails += 1
            print(f"BAD(agy-doc) got={got} expect={expect} | {cmd!r}")
    for tool, key, path, expect in AGY_FILE_CASES:
        total += 1
        # 상대 경로와 절대 경로 모두 테스트
        val = path if key == "Path" and not path.startswith(".") else os.path.join(ROOT, path)
        payload = {"hookEventName": "PreToolUse", "cwd": ROOT,
                   "toolCall": {"id": "t1", "name": tool, "args": {key: val}}}
        got = agy_outcome(run_proc("guard_files.py", payload, cwd=agents_dir))
        if got != expect:
            fails += 1
            print(f"BAD(agy-file) got={got} expect={expect} | {tool} {path}")

    # 3. verify_compile.py Stop hook 기본 형식 확인(Antigravity)
    for reason in ("USER_CANCELED", "NO_TOOL_CALL"):
        total += 1
        extra = {"CC_SKIP_VERIFY": "1"} if reason == "NO_TOOL_CALL" else None
        payload = {"hookEventName": "Stop", "cwd": ROOT, "terminationReason": reason, "continuationActive": False}
        proc = run_proc("verify_compile.py", payload, cwd=agents_dir, extra_env=extra)
        try:
            out = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            out = None
        if proc.returncode != 0 or not isinstance(out, dict) or out.get("decision") != "allow":
            fails += 1
            print(f"BAD(agy-stop) rc={proc.returncode} out={proc.stdout!r} | {reason}")
    print(f"{total - fails}/{total} 통과")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
