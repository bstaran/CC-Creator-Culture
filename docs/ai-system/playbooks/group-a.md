# 그룹 A 파이프라인(리팩토링, 버그 수정)

`/refactor-task`와 `/bugfix`가 공통으로 따르는 절차다. 두 스킬은 **기준을 고정하는 단계(3단계)**만 다르다.
오케스트레이터는 이 절차를 실행하는 메인 세션이다. 구현과 테스트 작성은 서브에이전트(또는 Orca 워커)에 맡기고, 오케스트레이터는 판단, 커밋, 상태 기록을 맡는다. 역할 지침 원본은 `.agents/agents/*.md`에 있다. Claude Code는 심볼릭 링크(`.claude/agents`)로 이를 서브에이전트로 자동 로드하고, 다른 에이전트(Antigravity, Codex 등)는 해당 역할 문서의 체크리스트를 참고해 자신의 서브에이전트나 워커에 위임하거나 순서대로 수행한다.

## 0. 시작 조건

- 이슈가 있어야 한다(`type: refactor` 또는 `type: bug`). 없으면 `/triage`로 먼저 분류하고 이슈를 등록한다.
- 작업은 사람이 시작한다(스킬 호출 = 시작 승인). 머지는 항상 사람이 한다.
- GitHub 명령에는 항상 `--repo <origin 저장소>`를 붙인다.

## 1. 상태 파일

- `docs/ai-system/tasks/<이슈번호>.md`가 있으면 읽고 이어서 진행한다. 없으면 `_template.md`를 복사해 만든다.
- 단계가 끝날 때마다 진행 로그, 결정 사항, 남은 일을 갱신한다.

## 2. worktree 준비

먼저 현재 위치가 이미 격리된 작업 worktree인지 확인한다(`git rev-parse --git-dir`과 `--git-common-dir`이 다르거나 `orca worktree current`가 성공하고, 현재 브랜치가 `dev`/`main`이 아닌 경우).

- **이미 격리된 작업 worktree(예: Orca worktree) 안에서 실행 중일 때**:
  - 중첩 worktree를 새로 만들지 않고 **현재 worktree(`$(git rev-parse --show-toplevel)`)를 그대로 사용**한다.
  - `git fetch origin`으로 `origin/dev`를 최신화한다.
  - 현재 브랜치 이름이 Orca 자동 생성 이름처럼 브랜치 규칙(`feature/`, `fix/`, `refactor/`, `chore/`, `docs/`)에 맞지 않고 작업 커밋이나 커밋하지 않은 변경도 없다면, `git branch -m <refactor|fix>/<이슈번호>-<짧은-요약>`으로 이름을 바꾼다. 이미 변경이 있다면 사용자에게 확인한 뒤 정한다.
  - Orca 환경에서 이슈가 아직 연결되지 않았다면 필요 시 `orca worktree set --worktree current --issue <이슈번호>`로 메타데이터를 연결한다.
- **메인 체크아웃(`dev`/`main`)에 있거나 별도 worktree가 필요할 때**:
  - **Orca 환경**(`orca` CLI로 관리하는 저장소):
    ```bash
    git fetch origin
    orca worktree create --name <이슈번호>-<짧은-요약> --base-branch origin/dev --branch <refactor|fix>/<이슈번호>-<짧은-요약> --issue <이슈번호>
    ```
  - **일반 로컬 CLI / CI 환경**:
    ```bash
    git fetch origin
    git worktree add --no-track .worktrees/<이슈번호> -b <refactor|fix>/<이슈번호>-<짧은-요약> origin/dev
    ```

- 이후 모든 쓰기 작업은 확정된 worktree 안에서 한다. 서브에이전트나 워커에게는 worktree의 절대 경로를 넘기고, 그 안에 중첩 worktree를 만들지 않는다.
- 상태 파일도 같은 worktree 안의 `docs/ai-system/tasks/<이슈번호>.md`에 쓰고 같은 브랜치에 커밋한다.

## 3. 기준 고정(트랙별)

| 트랙 | 기준 | 확인 |
|---|---|---|
| 리팩토링 | 변경 대상 동작을 검증하는 테스트. 기존 테스트로 부족하면 `test-writer`가 특성 테스트를 쓴다(`/characterize` 절차) | 현재 코드에서 **통과** |
| 버그 수정 | `test-writer`가 쓰는 재현 테스트 | 현재 코드에서 **버그 때문에 실패**(실패 메시지를 상태 파일에 기록) |

기준이 고정되면 테스트만 먼저 커밋한다: `test(<scope>): <이슈번호> 특성 테스트` 또는 `test(<scope>): <이슈번호> 재현 테스트`.
이 커밋 이후 기준 테스트 파일은 바꾸지 않는다. 바꿔야 한다면 멈추고 사람에게 이유를 보고한다.

## 4. 구현

`implementer`에게 다음을 넘긴다: worktree 경로, 이슈 요약, 기준 테스트 이름, 대상 모듈, 작업 범위에서 제외할 사항.

## 5. 검증(오케스트레이터가 직접 실행)

서브에이전트의 보고는 참고 자료다. 통과 여부와 수치는 **오케스트레이터가 직접 실행한 결과**로만 판단하고 상태 파일에 적는다. 보고가 비었거나 근거(수치, 파일)가 없으면 그 사실을 상태 파일의 "시스템 검증에서 발견한 점"에 남긴다. 기준 테스트를 커밋하기 전에도 오케스트레이터가 같은 방식으로 직접 실행해 기대한 대로 실패하거나 통과하는지 확인한다.

```bash
./gradlew :<모듈>:build             # 컴파일, 전체 테스트, ArchUnit
./gradlew :<모듈>:spotlessCheck
```

- `libs/common`을 바꿨다면 의존하는 서비스도 모두 검증한다.
- 리팩토링: 기준 테스트와 기존 테스트가 모두 통과해야 한다. 테스트 수가 줄거나 건너뜀 수가 늘지 않았는지 확인한다.
- 버그 수정: 3단계에서 실패하던 재현 테스트가 통과하고, 기존 테스트가 모두 통과해야 한다.
- ArchUnit 동결 저장소(`archunit_store`)가 바뀌었다면 위반이 **줄어든** 경우만 허용하고 함께 커밋한다.
- 실패하면 `implementer`에게 실패 내용을 넘겨 다시 맡긴다. 같은 방법으로 2회 실패하면 멈추고 원인과 미해결 범위를 보고한다.

### 구현 커밋과 검토 범위

검증한 변경은 오케스트레이터가 커밋한다. 추적하지 않은 파일까지 `git status --short`로 확인하고 변경이 남으면 리뷰를 시작하지 않는다. `git rev-parse HEAD`의 전체 SHA를 보관하고 `git diff --stat origin/dev...HEAD`에 실제 구현이 포함됐는지 확인한다. 수정 요청을 반영할 때도 검증과 커밋을 먼저 한다.

## 6. 리뷰

- 항상 `arch-reviewer`를 호출한다. Kafka 이벤트, outbox, 이벤트 소비자, Redis Lua, `/internal` API가 diff에 포함되면 `event-reviewer`도 병렬로 호출한다.
- 리뷰어에게 넘기는 것: 트랙과 기준(이슈 번호, 기준 테스트 이름), worktree 경로, 검토할 전체 SHA, 비교 범위(`origin/dev...HEAD`). 리뷰어는 `git -C <worktree> diff origin/dev...HEAD`로 변경 내용을 직접 읽는다. diff를 프롬프트에 옮겨 붙이지 않는다.
- "차단" 지적이 있으면 4단계로 돌아간다. **수정 요청은 최대 2회다**. 3회째에도 차단이 남으면 멈추고 사람에게 보고한다.
- "권고"는 반영 여부를 오케스트레이터가 판단하고, 반영하지 않은 권고는 PR 본문 참고사항에 적는다.
- 역할별 1차 리뷰어를 통과하면 다른 모델의 2차 의견을 받는다. Claude나 Codex 등 Gemini 외의 에이전트가 구현했을 때는 `/gemini-review`(인자 없음)를 실행하고, 이미 Gemini 기반 에이전트가 구현했다면 다른 에이전트/모델(예: Claude, Codex)로 교차 리뷰한다. 타당한 `blocker`, `major` 지적은 고치고 5단계 검증을 다시 실행한다. 2차 리뷰는 한 번만 실행하고, 판정 결과(또는 도구가 없어 건너뛴 사실)는 PR 본문 참고사항에 적는다.

## 7. PR

공유 문서와 PR 본문은 `/doc-write`로 작성하고 사람이 쓴 문서는 `/doc-review`로 교정한다. `agy`를 사용할 수 없으면 직접 작성하고 `--mark-skipped`로 기록한다. 생략 사유는 PR 참고사항에 남긴다.

1. 상태 파일과 공유 문서의 사실관계를 확인하고 커밋한다. 리뷰 후 커밋이 추가됐다면 해당 변경도 검토한다. 구현 변경은 검증과 역할별 리뷰를 다시 거친다.
2. 리뷰어가 확인한 전체 SHA로 검토 기록을 남긴다. 작업 트리가 깨끗해야 하며, 미해결 컴파일 기록은 `python3 .agents/hooks/verify_compile.py < /dev/null`로 재검증한다.
3. 테스트 결과에 `검증 상태 = 완료`, `검증 상태 = 생략`, `검증 상태 = 검증 불가` 중 하나를 한 줄로 적는다. 필수 검사를 실행할 수 없으면 검증 불가로 기록한다. 허용된 검사를 생략했다면 해당 항목과 사유를 덧붙인다. 실패한 검사는 수정한 뒤 재실행한다.
4. 아래 순서로 로컬 검사, push, 원격 대조를 진행한다. 각 명령이 실패하면 다음 단계로 넘어가지 않는다. 아래 예시는 리뷰 시점에 보관한 `REVIEWED_SHA`와 PR 본문 파일이 필요하다.

```bash
python3 scripts/ai/doc-review.py --record-review "$REVIEWED_SHA"
python3 scripts/ai/doc-review.py --check-pr --body-file .ai-cache/pr.md
git push -u origin HEAD
python3 scripts/ai/doc-review.py --check-pr --require-pushed --body-file .ai-cache/pr.md
```

검토한 SHA, 로컬 HEAD, 원격 브랜치가 일치해야 한다. 제출 전 승인이 필요한 환경에서는 제목, 본문, 담당자, 라벨과 연결 이슈를 제시해 승인을 받는다. `dev` 대상의 PR을 만들고 작성자를 담당자로 지정한다. PR 본문은 `--body-file`로 넘긴다. Claude Code와 Antigravity는 `gh pr create` 직전에도 hook으로 검사한다.

- 라벨: 연결된 이슈의 트랙 라벨(`type: bug`, `type: refactor`, `type: feature`, `type: infra`, `type: perf`)을 그대로 붙인다. AI 작업 체계 자체를 바꾸는 PR에는 `area: ai-system`을 붙인다. AI가 만든 PR에는 모두 `ai: generated`를 붙인다(주간 지표의 무수정 승인율 계산에 쓴다).
- 본문은 `.github/pull_request_template.md` 양식을 따른다. "테스트 결과"에는 실제 실행한 명령과 결과(통과 수, 건너뜀 수)를 적고, 버그 수정이면 수정 전 실패 메시지도 함께 적는다. "관련 이슈"에는 `Closes #<번호>`를 적는다.
- 리뷰 회차별 결과(판정, 차단 지적과 조치)를 참고사항에 요약한다.
- 머지는 하지 않는다. PR 링크를 보고하고 상태 파일을 "PR 열림"으로 갱신한다.

## 8. 정리

- PR 상태를 먼저 확인하고(`gh pr view <번호> --repo <origin 저장소> --json state`), `MERGED`나 `CLOSED`일 때만 worktree를 정리한다. 사람의 "머지했다"는 말만으로 정리하지 않는다.
  - Orca로 관리하는 worktree는 Orca UI 또는 `orca worktree rm --worktree <식별자>`로 정리한다(현재 세션이 실행 중인 worktree 자체는 삭제하지 않는다).
  - 일반 `git worktree add`로 만든 worktree는 `git worktree remove <worktree 경로>`로 정리한다.
- 리뷰에서 반복된 지적은 `docs/ai-system/metrics.md`의 피드백 기록에 남기고, 2회 이상 반복되면 `AGENTS.md`나 에이전트 지침 보강을 제안한다.
