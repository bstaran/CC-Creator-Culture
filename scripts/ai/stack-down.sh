#!/usr/bin/env bash
# 로컬 전체 스택을 내린다. 기본은 데이터(볼륨)를 남긴다.
# 사용법: scripts/ai/stack-down.sh [--volumes]   (--volumes: DB, Kafka 데이터까지 삭제)
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
extra=()
[[ "${1:-}" == "--volumes" ]] && extra=(--volumes)

env_args=()
if [[ -f .env ]]; then
  env_args=(--env-file .env)
else
  common_git_dir="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
  if [[ -n "$common_git_dir" ]]; then
    main_env="$(dirname "$common_git_dir")/.env"
    [[ -f "$main_env" ]] && env_args=(--env-file "$main_env")
  fi
fi
docker compose ${env_args[@]+"${env_args[@]}"} -f compose.yaml -f compose.apps.yaml down ${extra[@]+"${extra[@]}"}
echo "[stack-down] 완료${extra:+ (볼륨 삭제)}"
