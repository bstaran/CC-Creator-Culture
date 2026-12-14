#!/usr/bin/env bash
# 정리 작업이 성공해도 스택 시작 또는 스모크 검증의 실패는 그대로 반환한다.
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)" || exit 2
status=0
"$here/stack-up.sh" "$@" && "$here/smoke-gateway.sh" || status=$?
cleanup=0
"$here/stack-down.sh" || cleanup=$?
if [[ $status == 0 ]]; then
  status=$cleanup
fi
exit "$status"
