#!/usr/bin/env python3
"""PreToolUse(파일 읽기/수정/검색) 차단 hook.

- 비밀 값 파일(.env, *.tfvars, backend.hcl, *.tfstate) 읽기와 수정을 막는다. *.example은 허용한다.
- 이미 있는 Flyway 마이그레이션 파일의 수정을 막는다(새 버전 파일 추가는 허용).
- Claude Code(exit 2 + stderr)와 Antigravity(exit 0 + stdout JSON) 형식을 모두 지원한다.
"""
from __future__ import annotations

import json
import os
import re
import sys

AGY_MODE = False
WRITE_TOOLS = {
    "Edit", "Write", "NotebookEdit",
    "edit_file", "write_file", "replace_file_content", "multi_replace_file_content", "write_to_file",
}


def block(reason: str) -> None:
    msg = f"[guard-files] 차단: {reason}"
    if AGY_MODE:
        print(json.dumps({"decision": "deny", "reason": msg}, ensure_ascii=False))
        sys.exit(0)
    print(msg, file=sys.stderr)
    sys.exit(2)


def allow() -> None:
    if AGY_MODE:
        print(json.dumps({"decision": "allow"}))
    sys.exit(0)


def is_secret(path: str) -> bool:
    name = os.path.basename(path.rstrip("/"))
    if name.endswith(".example"):
        return False
    if name == ".env" or name.startswith(".env."):
        return True
    if name.endswith(".tfvars") or name == "backend.hcl":
        return True
    if ".tfstate" in name:
        return True
    return False


def main() -> None:
    global AGY_MODE
    try:
        payload = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    AGY_MODE = "toolCall" in payload or "hookEventName" in payload
    if AGY_MODE:
        tc = payload.get("toolCall") or {}
        tool = tc.get("name") or ""
        tool_input = tc.get("args") or {}
        path = (
            tool_input.get("Path")
            or tool_input.get("TargetFile")
            or tool_input.get("AbsolutePath")
            or tool_input.get("File")
            or tool_input.get("SearchPath")
            or ""
        )
    else:
        tool = payload.get("tool_name") or ""
        tool_input = payload.get("tool_input") or {}
        path = tool_input.get("file_path") or tool_input.get("notebook_path") or tool_input.get("path") or ""
    if not path:
        allow()

    if is_secret(path):
        block(f"`{path}`는 비밀 값 파일이라 읽거나 고치지 않는다. 필요한 키 이름은 `.env.example`이나 `*.example`에서 확인한다.")

    check_path = path
    if not os.path.isabs(check_path) and payload.get("cwd"):
        check_path = os.path.join(payload["cwd"], check_path)
    norm_path = check_path.replace("\\", "/")
    if tool in WRITE_TOOLS and re.search(r"/db/migration/V[^/]*\.sql$", norm_path) and os.path.exists(check_path):
        block(f"이미 있는 Flyway 마이그레이션(`{os.path.basename(path)}`)은 수정하지 않는다. 새 버전 파일을 추가한다.")

    allow()


if __name__ == "__main__":
    main()
