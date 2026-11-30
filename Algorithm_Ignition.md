# Algorithm Ignition

## 1) 목적
- 점화(Ignitor) 동작을 상태 기반으로 제어하고, 실패/이상 패턴을 조기에 감지하여 안전하게 정지한다.
- 기존 출력 포맷(UART/MQTT)에서 ignitor 상태를 그대로 확인할 수 있도록 호환성을 유지한다.

## 2) 상태 정의 (현재 코드)
- `OFF` : 점화 비활성
- `OnGoing` (`ONG`) : 점화 진행(릴레이 ON)
- `ON` : 발화 안정 상태(릴레이 OFF)
- `OffGoing` (`OFG`) : 보조 점화(ASSIST, 펄스 구동)

## 3) 입력/판정 변수
- 온도: `TC_NEAR_IGNITOR(t1)`, `TC_FAR_IGNITOR(t2)`
- 연무 ADC: `smoke`
- 레시피 임계값:
  - `ignite_t1`, `ignite_t2` (점화 완료 기준)
  - `reignite_t1`, `reignite_t2` (유지/재점화 기준)

## 4) 핵심 타이머/임계값
- 점화 완료 확정: `IGNITOR_CONFIRM_MS = 5s`
- 안정 상태 이탈 확정: `IGNITOR_DROP_MS = 10s`
- 보조 점화 회복 확정: `IGNITOR_RECOVER_MS = 8s`
- ASSIST 펄스: `ON 2s / OFF 15s`
- ASSIST 최대 지속: `60s`
- 재점화 최대 시간: `120s`
- 저온 지속 실패: `45s`
- 과열 지속 실패: `10s`
- 패턴 이상 윈도우: `20s`, 반복 한계: `3회`

## 5) PASS 케이스 Time Chart

```mermaid
sequenceDiagram
    participant Fire as FIRE_IGNITION
    participant Ctrl as Ignitor Control
    participant HW as Ignitor Relay
    participant Heat as HEAT_RAMP_UP

    Fire->>Ctrl: 점화 시작(setIgnitorCommand(true))
    Ctrl->>HW: ON (OnGoing)
    Note over Ctrl: t1>=ignite_t1, t2>=ignite_t2, smoke ready
    Note over Ctrl: 조건 5초 연속 유지(IGNITOR_CONFIRM_MS)
    Ctrl->>HW: OFF (ON 상태 진입)
    Ctrl->>Heat: FIRE -> HEAT 전이
```

요약 타임라인:
- `t=0s`: OnGoing 시작, ignitor relay ON
- `t=0~N`: 온도/연무 상승 대기
- `t=N~N+5s`: 점화 조건 연속 유지 확인
- `t=N+5s`: `ON` 전이, relay OFF, HEAT 단계 진행

## 6) ERROR 케이스 Time Chart

### Case A: 저온 지속 / 재점화 실패
```mermaid
sequenceDiagram
    participant Stable as ON(안정)
    participant Assist as OffGoing(ASSIST)
    participant Rekindle as OnGoing(REKINDLE)
    participant Fail as OFF+Error

    Stable->>Assist: t1/t2/smoke 저하가 10s 지속
    Note over Assist: 2s ON / 15s OFF 펄스
    Assist->>Rekindle: severeLow 또는 ASSIST 60s 초과
    Rekindle->>Rekindle: 재시도 카운트 증가
    Note over Rekindle: 저온 45s 지속 또는 120s timeout
    Rekindle->>Fail: retry limit 초과/timeout/cold persist
```

### Case B: 과열/급상승
```mermaid
sequenceDiagram
    participant Ctrl as Ignitor Control
    participant Fan as Fan DAC
    participant Fail as Error Latch

    Ctrl->>Fan: 과열 절대값 또는 상승률 감지 시 팬 상향
    Note over Ctrl: 과열 상태 10s 지속 감시
    Ctrl->>Fail: 과열 지속 시 에러 기록
```

### Case C: 급등-급락 반복 패턴
```mermaid
sequenceDiagram
    participant ON as ON(안정)
    participant Detect as Pattern Detect
    participant RE as OnGoing(REKINDLE)

    ON->>Detect: 급상승 감지
    Detect->>Detect: 이후 급하강 감지 시 count++
    Note over Detect: 20s 윈도우 내 count >= 3
    Detect->>RE: 불안정 연소 판단 후 재점화
```

## 7) UART / MQTT 출력 연동 포인트
- UART Debug JSON (`Batagota::printDebugJSON`)
  - `ig_st`, `ig_nm`, `ig_on`, `ig_off`, `ig_t1`, `ig_t2`
- MQTT Status JSON (`MQTTService::publish`)
  - `ig_st`, `ig_nm`, `ig_on`, `ig_off`, `ig_t1`, `ig_t2`

즉, 기존 관측 포맷에서 ignitor 상태를 그대로 확인 가능하다.

## 8) 운용 체크리스트
- 점화 시작 직후 `ig_st=1(ONG)` 확인
- 발화 안정 후 `ig_st=2(ON)` 확인
- 보조 점화 시 `ig_st=3(OFG)` 확인
- 실패 시 `ig_st=0(OFF)` + 오류 이력(`ERR_HIST_*`) 확인
