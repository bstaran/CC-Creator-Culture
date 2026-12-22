# AGENTS.md

크리에이터 커머스 MSA(`cc-service`). Java 21, Spring Boot 4.1.1, Spring Cloud 2025.1.2, Gradle 멀티모듈 프로젝트다.
Claude Code, Antigravity(Gemini), Codex 등 이 저장소에서 동작하는 모든 AI 에이전트가 공통으로 따르는 규칙이다. 전체 구조와 요청 흐름은 `docs/architecture.md`, AI 작업 체계는 `docs/ai-system/README.md`(소개), `guide.md`(사용 방법), `decisions.md`(설계 결정), `plan.md`(초기 설계안, 트랙 기준)를 참고한다.

## 모듈

| 모듈 | 역할 |
|---|---|
| `apps/user-service` | 인증(JWT), 사용자, 크리에이터 승인, 팔로우, 알림 |
| `apps/product-service` | 상품, 카테고리/해시태그, 리더보드(Redis ZSET), 위시리스트, 리뷰 |
| `apps/order-service` | 장바구니, 주문, 결제, 쿠폰(Redis Lua) |
| `apps/embedding-service` | Python 임베딩 서비스(Gradle 모듈 아님) |
| `libs/common` | 공통 응답, 예외, Kafka 이벤트, 보안 어노테이션, 식별자 |
| `infra/gateway`, `infra/eureka-server`, `infra/config-server` | 게이트웨이(JWT 필터), 서비스 탐색, 중앙 설정 |
| `infra/terraform` | AWS(ECS 등) 및 OCI 인프라 코드 |
| `config-repo/` | 서비스별, 프로필별 설정(`<서비스>-<local\|dev\|prod>.yaml`) |
| `load-test/` | k6 부하 테스트 |

## 명령

`java`가 PATH에 없으면 `JAVA_HOME`을 JDK 21로 지정한 뒤 실행한다.

```bash
./gradlew :apps:order-service:test                                            # 모듈 테스트
./gradlew :apps:order-service:test --tests '*OrderCancellationServiceTest'    # 단일 테스트
./gradlew :apps:order-service:build                                           # CI와 같은 검증(컴파일 + 테스트)
./gradlew build                                                               # 전체 빌드 및 테스트
./gradlew :apps:order-service:spotlessCheck                                   # 포맷 검사(origin/dev 대비 바뀐 파일만)
./gradlew :apps:order-service:spotlessApply                                   # 포맷 자동 수정
scripts/ai/stack-smoke.sh   # 로컬 전체 스택 기동, 게이트웨이 스모크, 종료(Docker, .env 필요)
```

- 포맷은 기본 규칙(미사용 import 제거, 줄 끝 공백 제거, 파일 끝 개행)만 검사한다. 들여쓰기와 import 순서는 강제하지 않으므로, 파일을 고칠 때 그 파일의 기존 스타일을 따른다. 포맷 검사는 `build`에 포함되지 않고 모듈 CI에서 따로 실행한다.
- 모듈 경로는 `:apps:<서비스>`, `:infra:<모듈>`, `:libs:common`이다. 변경한 모듈을 검증하고, `libs/common`을 수정했다면 이에 의존하는 서비스도 모두 검증한다.
- 테스트 로그가 길다(`show-sql`). 실행 결과는 종료 코드와 `<모듈>/build/reports/tests/test/index.html`로 확인한다.
- 테스트 프로필과 DB 구성은 서비스마다 다르다(서비스별 `AGENTS.md` 참고). Docker가 없으면 `product-service` 통합 테스트는 실패하고, `disabledWithoutDocker = true`가 붙은 테스트는 실패하지 않고 건너뛴다. 통합 테스트 통과를 근거로 삼을 때는 건너뛴 테스트가 없는지 `build/test-results`에서 확인한다.
- 로컬 전체 스택은 README의 `docker compose ... up` 명령으로 실행한다. 도메인 서비스(`user-service`, `product-service`, `order-service`)는 포트를 직접 노출하지 않으며 게이트웨이(`127.0.0.1:8080`)를 통해서만 접근할 수 있다.
- 로컬 전체 스택(`stack-up.sh`)과 성능 측정(`perf-compare.py`)은 Compose 프로젝트명과 호스트 포트를 공유하므로 한 번에 worktree 1개에서만 실행한다(코드 수정, 단위 테스트, 빌드, 리뷰는 여러 worktree에서 병렬 실행 가능). worktree에 `.env`가 없으면 `stack-up.sh`와 `stack-down.sh`가 메인 저장소 루트의 `.env`를 자동으로 찾아 넘긴다.

## 코드 구조 규칙

서비스 코드는 `com.sub9.<서비스>.<도메인>.{domain,application,infrastructure,presentation}` 구조다.

- `domain`: 모델, 도메인 예외. JPA 어노테이션은 현재 허용한다(엔티티가 도메인 모델을 겸함). `application`, `infrastructure`, `presentation`을 import하지 않는다.
- `application`: `service`, `dto`, 포트. 외부 의존은 아웃바운드 포트 인터페이스로 두고 `infrastructure`가 구현한다. 포트 패키지 이름은 도메인마다 다르다(대부분 `port/in`, `port/out`이며, `order`와 `auth`는 `port/input`, `port/output`). 새 코드는 해당 도메인의 기존 이름을 따른다.
- `infrastructure`: 영속성(JPA, QueryDSL), 외부 클라이언트(Feign), Kafka, outbox, 스케줄링.
- `presentation`: 컨트롤러, 요청/응답 DTO.

알려진 위반: `application`에서 `presentation` DTO(일부는 `infrastructure`)에 의존하는 클래스가 34개 있다. **새 위반을 만들지 않는다.** 기존 위반은 리팩토링 이슈로만 고친다.

- 각 서비스의 `architecture/LayerArchitectureTest`(ArchUnit)가 위 규칙을 검사한다. 기존 위반은 `src/test/resources/archunit_store`에 동결되어 있어 통과하고, 새 위반은 테스트 실패로 드러난다.
- 동결 저장소에 위반을 직접 추가하거나 `allowStoreCreation`을 켜서 실패를 덮지 않는다. 기존 위반을 고치면 저장소에서 자동으로 빠지므로 그 변경은 함께 커밋한다.
- 커버리지: 테스트 후 `<모듈>/build/reports/jacoco/test/`에 리포트가 생긴다. 요약은 `python3 scripts/ai/coverage-summary.py`로 확인한다.

## 테스트 작성

- 테스트 메서드 이름은 영어 camelCase로 쓰고, 한국어 설명은 `@DisplayName("한국어 문장")`으로 붙인다(예: `void cancelOrderRestoresCoupon()` + `@DisplayName("주문을 취소하면 쿠폰이 복구된다")`). 클래스와 `@Nested` 그룹도 같은 방식이다.
- 기존 테스트의 한국어 메서드 이름은 그대로 두고, 새로 쓰거나 고치는 테스트부터 이 규칙을 따른다.
- ArchUnit `@ArchTest`는 필드 대신 메서드로 쓴다(`@DisplayName`은 필드에 붙일 수 없다). ArchUnit 엔진은 리포트에 `@DisplayName`을 표시하지 않고 메서드 이름을 쓴다.

## 문서 작성

PR 본문, 이슈 본문, `README.md`, `docs/`(소개, 설계 결정, 가이드, 지표, 작업 기록) 같은 공유 문서에 적용한다. 독자는 이 작업의 세부 맥락은 모르지만 MSA, CI/CD, hook, 시크릿, 오케스트레이터 같은 기본 개발과 인프라 용어는 아는 백엔드/인프라 엔지니어(팀원, 면접관)다. AI가 쓰는 공유 문서는 `/doc-write`로 Gemini가 쓴다. Claude는 사실 초안을 만들고 결과물의 사실만 대조하며, 문장은 직접 고치지 않는다. 사람이 직접 쓴 글은 `/doc-review`로 교정한다.

- 문체: 공유 문서(`README.md`, `docs/`, PR/이슈 본문)는 담백한 실무 합쇼체(`~합니다`)로 통일한다. AI 전용 지침(`AGENTS.md`, `.agents/`, `.claude/`, `playbooks/`)은 기존 평서체(`~한다`)를 유지한다.
- 첫머리에 무엇이 바뀌고 왜 필요한지를 두세 문장으로 쓴다. 세부 내용은 그 뒤에 둔다.
- 제목은 명사형으로 쓴다(예: "배경", "작업 흐름"). 질문형이나 문장형 제목은 쓰지 않는다.
- 독자가 판단하는 데 필요한 내용만 쓴다. 명령 옵션, 내부 함수 이름, 리뷰 지적 번호 같은 구현 세부는 꼭 필요할 때만 쓰고, 나머지는 파일 경로로 대신한다.
- 프로젝트 고유 개념(트랙 A/B/C, 특성 테스트, 동결 위반)과 생소한 모델/도구명(`agy`, `hydrogen`/`neon`, `Fable`)만 처음 나올 때 짧게 설명한다. 일반 개발 용어를 억지로 순화하지 않는다(`비밀 값` → `시크릿`/`.env`, `생각 수준`/`토큰` → `추론 강도`/`토큰`, `다른 회사 모델` → `이종 모델(Gemini)`, `작업을 지휘하는 AI` → `오케스트레이터`).
- AI 특유의 말투를 피한다: "이 문서는 ~를 정리합니다" 같은 메타 도입문, 대칭형 3단 나열, 선언형 문장 소제목의 기계적 반복, "사람이 ~합니다"의 반복을 쓰지 않고 문맥에 맞게 자연스럽게 풀어 쓴다.
- 맥락 없는 짧은 도입문("결과를 거릅니다.", "정리합니다.")을 쓰지 않고, 주어와 대상이 갖춰져 뜻이 통하게 쓴다.
- 한 항목 안에 짧은 문장을 마침표로 끊어 나열하거나 괄호에 긴 설명을 넣지 않는다. 소설체, 수사적 표현, 과장 없이 사실과 근거만 쓴다.
- 가운뎃점(`·`)은 쓰지 않는다. 나열은 쉼표, 슬래시, 목록으로 쓴다.

## 변경 시 주의

- **DB 스키마**: Flyway 마이그레이션 경로는 `apps/<서비스>/src/main/resources/db/migration/V<n>__<설명>.sql`이다. 이미 있는 마이그레이션 파일은 수정하지 않고 새 버전을 추가한다.
- **Kafka 이벤트**: 이벤트 클래스는 `libs/common`의 `kafka` 패키지에 있고 여러 서비스가 소비한다. 필드 변경 시 하위 호환을 유지하고, 생산자와 소비자를 함께 확인한다. 주문, 결제, 카테고리/해시태그 이벤트는 outbox를 거쳐 발행한다(`KafkaTemplate`으로 직접 발행하는 코드를 추가하지 않는다). 이벤트 구조는 `EventSchemaSnapshotTest`가 스냅샷(`libs/common/src/test/resources/schema/events/`)으로 고정한다. 구조를 바꾸면 이 테스트가 실패하며, 의도한 변경일 때만 `SCHEMA_SNAPSHOT_UPDATE=true`로 스냅샷을 갱신해 함께 커밋한다.
- **게이트웨이 라우트**: `config-repo/gateway-local.yaml`, `gateway-dev.yaml`, `gateway-prod.yaml` 세 파일을 함께 수정한다. 새 API를 추가하면 라우트가 누락되지 않았는지 확인한다.
- **서비스 간 동기 호출**: OpenFeign을 사용한다. 내부 API 경로와 인증 헤더 처리 규칙은 기존 클라이언트를 확인해 따른다.

## 작업 방식

- 작업은 트랙으로 분류해서 진행한다. 기준은 `docs/ai-system/plan.md` 3장이다.
  - **A(성공 기준이 레포 안에 있음)**: 리팩토링, 버그 수정. 리팩토링은 동작을 바꾸지 않으며 기존 테스트가 기준이다. 테스트가 부족하면 특성 테스트를 먼저 작성한다. 버그 수정은 실패하는 재현 테스트를 먼저 작성한다.
  - **B(기준을 만들어야 함)**: 기능 개발, 조사/문서. 기능 개발은 승인된 스펙과 요구사항 테스트 없이 구현을 시작하지 않는다.
  - **C(실행 환경에서 확인)**: 인프라/배포, 성능. 변경 초안, 로컬 검증, 예상 plan 요약, 측정까지만 수행한다. `terraform plan`, apply, 배포는 사람이 CI에서 한다.
- 진행 상태(확인한 내용과 남은 작업)는 `docs/ai-system/tasks/<이슈번호>.md`에 기록한다.
- 스킬과 역할 지침 원본은 `.agents/skills/`와 `.agents/agents/`에 두고, `.claude/skills`와 `.claude/agents`는 호환용 심볼릭 링크로 연결한다. Claude Code는 `.claude/agents/`를 서브에이전트로 자동 로드하고, 다른 에이전트는 `.agents/agents/`의 역할 체크리스트를 참고해 자신의 서브에이전트나 Orca 워커에 위임하거나 순서대로 수행한다.
- 같은 방법으로 2회 실패하면 멈추고 상황을 보고한다.

## Git

- 브랜치: `feature/`, `fix/`, `refactor/`, `chore/`, `docs/` 접두사를 쓴다. PR 대상은 `dev`다.
- worktree: 이미 격리된 작업 worktree(예: Orca worktree, `dev`/`main`이 아닌 브랜치)에서 실행 중이면 중첩 worktree를 새로 만들지 않고 현재 worktree를 그대로 쓴다. Orca가 자동 생성한 임시 브랜치에서 새 이슈 작업을 시작할 때는 커밋 전에 `git branch -m`으로 규칙에 맞는 브랜치 이름으로 맞춘다. 별도 worktree가 필요하면 Orca 환경에서는 `orca worktree create`를, 일반 로컬/CI 환경에서는 `git worktree add --no-track .worktrees/<이슈번호> ...`를 쓴다(상세 절차는 `docs/ai-system/playbooks/group-a.md` 2장).
- 커밋: `type(scope): 한국어 요약` 형식이다(예: `fix(order): 내부 API 인증 헤더 검사 제외`). scope는 모듈이나 도메인(`order`, `product`, `user`, `common`, `infra`, `ci`, `config`)을 쓴다.
- 검증 후 오케스트레이터가 구현과 상태 파일을 커밋한다. 작업 트리가 깨끗한지 확인하고 리뷰어에게 전체 SHA와 비교 범위를 준다. 리뷰를 마치면 `python3 scripts/ai/doc-review.py --record-review <검토한 전체 SHA>`로 기록한다. 추가 커밋은 변경 범위를 다시 검토하고 기록한다.
- PR 본문은 `.github/pull_request_template.md` 양식을 채운다. 테스트 항목에는 실제 실행한 명령과 결과를 적는다.
- PR 라벨: 연결된 이슈의 트랙 라벨(`type: ...`)을 그대로 붙인다. AI 작업 체계(스킬, 에이전트, hooks, 절차) 변경에는 `area: ai-system`을 붙인다. AI가 만든 PR에는 `ai: generated`를 함께 붙인다.

## 금지

- `.env`와 비밀 값 읽기, 출력, 커밋(예시는 `.env.example`만 참고)
- `terraform apply`/`destroy`, 배포 워크플로우(`deploy-dev`, `aws-deploy`) 실행, AWS 리소스 변경
- `origin` 외 원격에 push, 다른 레포에 PR 생성, `dev`/`main`에 직접 push
- 테스트 통과를 위한 테스트 삭제 또는 `@Disabled` 처리, 검증 단계 건너뛰기(`-x test` 등)

## 자동 검사(hooks)과 에이전트별 적용

차단과 컴파일 검증 스크립트 원본은 `.agents/hooks/`에 1세트로 두고(python3 3.9+ 필요), 에이전트별 설정 파일이 같은 스크립트를 호출한다.

- **Claude Code**: `.claude/settings.json`에서 자동 실행
- **Antigravity**: `.agents/hooks.json`에서 자동 실행
- **Codex 등 프로젝트 hook을 자동 실행하지 않는 에이전트**: 아래 금지 사항과 작업 마무리 검증(`spotlessCheck`, `compileJava`, `compileTestJava`), PR 생성 전 리뷰 및 문서 기록 확인(`python3 scripts/ai/doc-review.py --check-pr --require-pushed --body-file <PR 본문 파일>`)을 직접 실행한다.

공통 hook은 다음과 같이 동작한다.

- `guard_bash.py`: terraform plan/apply/destroy/state 등, 워크플로우 수동 실행, 클라우드 CLI 쓰기 명령(`aws`, `oci`는 조회만 허용), 이미지 push, `origin` 외 push, `dev`/`main` push, force push, `.env` 접근, `-x test`, PR 머지와 승인, `spec: approved` 라벨 부착을 차단한다. push는 force 변형(`+refspec`, `-uf`)과 `--mirror`, `--all`, 원격 브랜치 삭제도 막고, `git remote` 변경과 명령 실행이 가능한 git 설정(`alias.` 등)도 막는다.
- `guard_files.py`: 비밀 값 파일(`.env`, `*.tfvars`, `backend.hcl`, `*.tfstate`) 읽기와 수정, 기존 Flyway 마이그레이션 수정을 차단한다.
- `guard_bash.py`(PR 생성): `gh pr create`를 실행할 때 검토한 SHA, 미해결 컴파일, 공유 문서와 PR 본문(`--body-file`)의 작성, 교정 또는 생략 기록을 확인한다. 비교 오류와 검사 실행 오류도 차단한다. AI 전용 지침과 프롬프트는 공유 문서 검사에서 제외한다.
- `guard_reviewer.py`(리뷰어 에이전트 전용): 리뷰어(`arch`, `event`, `schema`, `infra`)의 Bash 사용을 읽기 전용 git 명령(`diff`, `log`, `show` 등)으로 제한한다. 각 에이전트 정의(`.agents/agents/*-reviewer.md`)의 `hooks`에 등록되어 있다.
- `verify_compile.py`(Stop): 삭제와 이동을 포함한 미커밋 Java/Gradle 변경에 포맷 검사와 컴파일을 실행한다. 반복 실패 시 재시도는 중단하되 미해결 모듈이 남으면 PR 검사를 통과할 수 없다. JDK 누락과 시간 초과도 포함한다. 복구 후 `python3 .agents/hooks/verify_compile.py < /dev/null`로 재검사한다.

GitHub 브랜치 보호는 별도 설정이다. 로컬 hook과 CI가 강제 머지 제한을 보장하지 않는다.

하네스를 고치면 `python3 .agents/hooks/test_guards.py`와 `python3 -m unittest discover -s scripts/ai -p 'test_*.py'`를 실행한다. CI 설정은 `.github/workflows/ci-ai.yml`을 따른다. hook이 차단하면 우회하지 말고 사유를 사용자에게 보고한다.
