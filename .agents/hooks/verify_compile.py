#!/usr/bin/env python3
"""Stop 검증 hook: 커밋되지 않은 Java/Gradle 변경이 있으면 해당 모듈의 포맷 검사와 컴파일을 실행한다.

- 변경 파일을 Gradle 모듈로 묶어 `spotlessCheck compileJava compileTestJava`만 실행한다(테스트는 작업 스킬에서 돌린다).
- 세션 작업 디렉터리(Orca worktree 등)의 체크아웃만 본다. 별도 worktree(`.worktrees/<n>`)의 변경은 작업 스킬이 직접 빌드해 확인한다.
- 같은 변경 내용으로 이미 통과했다면 다시 돌리지 않는다(.git 안에 해시 저장).
- 첫 실패 시 수정을 요청한다. 재실패 시 반복 호출을 중단하고, 미해결 모듈이 통과하기 전까지 PR 생성을 막는다.
- JDK 미설치와 시간 초과도 미해결로 기록한다. CC_SKIP_VERIFY=1은 기존 미해결 기록을 지우지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

APP_MODULES = [":apps:user-service", ":apps:product-service", ":apps:order-service"]
MODULE_DIRS = {
    "apps/user-service/": ":apps:user-service",
    "apps/product-service/": ":apps:product-service",
    "apps/order-service/": ":apps:order-service",
    "infra/gateway/": ":infra:gateway",
    "infra/eureka-server/": ":infra:eureka-server",
    "infra/config-server/": ":infra:config-server",
    "libs/common/": ":libs:common",
}
ROOT_BUILD_FILES = {"build.gradle", "settings.gradle", "gradle/wrapper/gradle-wrapper.properties"}
AGY_MODE = False
AGY_SKIP_REASONS = {"USER_CANCELED", "ERROR", "MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS", "MAX_TOKEN_BUDGET_EXCEEDED"}


def allow_stop(msg: str | None = None) -> None:
    if AGY_MODE:
        out = {"decision": "allow"}
        if msg:
            out["reason"] = f"[verify-compile] {msg}"
        print(json.dumps(out, ensure_ascii=False))
        sys.exit(0)
    if msg:
        print(json.dumps({"systemMessage": f"[verify-compile] {msg}"}, ensure_ascii=False))
    sys.exit(0)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, timeout=30, check=True).stdout


def changed_files() -> list[str]:
    # 이름 변경은 삭제와 추가로 나누어 이전 모듈과 새 모듈을 모두 검사한다.
    status = git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    return [entry[3:] for entry in status.split("\0") if entry]


def modules_for(files: list[str]) -> list[str]:
    mods: set[str] = set()
    for f in files:
        if f in ROOT_BUILD_FILES:
            return sorted(set(MODULE_DIRS.values()))
        if not (f.endswith(".java") or f.endswith(".gradle")):
            continue
        for prefix, mod in MODULE_DIRS.items():
            if f.startswith(prefix):
                mods.add(mod)
                if mod == ":libs:common":
                    mods.update(APP_MODULES)
    return sorted(mods)


def fingerprint(files: list[str]) -> str:
    h = hashlib.sha256(git("rev-parse", "HEAD").encode())
    for f in sorted(files):
        h.update(os.fsencode(f) + b"\0")
        try:
            data = Path(f).read_bytes()
        except FileNotFoundError:
            h.update(b"D")
        else:
            h.update(b"F" + hashlib.sha256(data).digest())
    return h.hexdigest()


def java_available() -> bool:
    home = os.environ.get("JAVA_HOME")
    if home and os.path.exists(os.path.join(home, "bin", "java")):
        return True
    return shutil.which("java") is not None


def main() -> None:
    global AGY_MODE
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    AGY_MODE = any(k in payload for k in ("hookEventName", "continuationActive", "terminationReason"))
    if os.environ.get("CC_SKIP_VERIFY") == "1":
        allow_stop()
    if AGY_MODE and (payload.get("terminationReason") in AGY_SKIP_REASONS or payload.get("fullyIdle") is False):
        allow_stop()

    if payload.get("cwd") and os.path.isdir(payload["cwd"]):
        os.chdir(payload["cwd"])

    try:
        root = git("rev-parse", "--show-toplevel").strip()
        os.chdir(root)
        git_dir = Path(git("rev-parse", "--absolute-git-dir").strip())
    except (subprocess.SubprocessError, OSError):
        allow_stop("저장소를 확인하지 못해 검증할 수 없다. 작업 위치를 확인한다.")

    state_file = git_dir / "ai-verify-compile"
    unresolved = git_dir / "ai-verify-unresolved"
    try:
        files = [f for f in changed_files() if f.endswith((".java", ".gradle")) or f in ROOT_BUILD_FILES]
        mods = modules_for(files)
        # 실패 후 커밋하거나 원복했더라도 해당 모듈이 다시 통과해야 한다.
        recovering = unresolved.exists()
        if recovering:
            pending = set(unresolved.read_text().splitlines())
            known = set(MODULE_DIRS.values())
            mods = sorted(set(mods) | (pending if pending and pending <= known else known))
        if not mods:
            allow_stop()
        fp = fingerprint(files)
    except (subprocess.SubprocessError, OSError):
        unresolved.write_text("")
        allow_stop("변경 파일을 확인하지 못해 검증할 수 없다. 재검증 전에는 PR을 만들 수 없다.")

    if not recovering and state_file.exists() and state_file.read_text().strip() == fp:
        allow_stop()

    # 실행 도중 hook이 중단되어도 검증을 마친 것으로 처리하지 않는다.
    unresolved.write_text("\n".join(mods))
    if not java_available():
        allow_stop("JDK 21을 찾지 못해 검증할 수 없다. JAVA_HOME 설정 후 다시 검증해야 PR을 만들 수 있다.")

    tasks = [t for m in mods for t in (f"{m}:spotlessCheck", f"{m}:compileJava", f"{m}:compileTestJava")]
    try:
        result = subprocess.run(
            ["./gradlew", *tasks, "-q", "--console=plain"],
            capture_output=True, text=True, timeout=540,
        )
    except subprocess.TimeoutExpired:
        allow_stop(f"컴파일 검증이 시간 안에 끝나지 않았다({', '.join(mods)}). 재검증 전에는 PR을 만들 수 없다.")
    except OSError:
        allow_stop("Gradle을 실행할 수 없다. 재검증 전에는 PR을 만들 수 없다.")

    if result.returncode == 0:
        state_file.write_text(fp)
        unresolved.unlink()
        allow_stop()

    output = (result.stdout + result.stderr).strip()
    tail = "\n".join(output.splitlines()[-40:])
    if "spotlessJavaCheck" in output and "format violations" in output:
        kind = "포맷 위반"
        hint = "`./gradlew " + " ".join(f"{m}:spotlessApply" for m in mods) + "`로 고친 뒤 마무리한다."
    else:
        kind = "컴파일 실패"
        hint = "고친 뒤 마무리한다."
    already_continued = (
        bool(payload.get("continuationActive")) or int(payload.get("executionNum") or 0) > 1
        if AGY_MODE else bool(payload.get("stop_hook_active"))
    )
    if already_continued:
        allow_stop(f"{kind}가 남아 있다({', '.join(mods)}). PR을 만들 수 없다. 사용자에게 상황을 보고할 것.\n{tail}")
    msg = f"[verify-compile] {kind}({', '.join(mods)}). {hint}\n{tail}"
    if AGY_MODE:
        print(json.dumps({"decision": "continue", "reason": msg}, ensure_ascii=False))
        sys.exit(0)
    print(msg, file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
