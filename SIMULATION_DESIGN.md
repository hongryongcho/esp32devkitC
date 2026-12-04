# SIMULATION_DESIGN.md — 시뮬레이션 / 운용 모니터 / 부팅 구조 설계

> 상태: **초안 v0.2 (2026-11-30)** — 설계 합의용 문서. 본 문서 내용은 아직 코드에 반영되지 않았다.
> v0.2 변경: 보드레이트 921600 확정, TC 이동평균 설정화, SLAVE = CAN 전용 원격 I/O(알고리즘 없음), CAN ID 체계 개정 채택, pull-down 10kΩ 반영.
> 근거 표기: **[코드]** 현재 코드에서 확인 / **[사실]** ESP32·라이브러리·부품의 일반 사실 / **[확인 필요]** 구현 전 측정·검증 필요

관련 문서: [ALGORITHM_FLOWCHART.md](ALGORITHM_FLOWCHART.md) · [Algorithm_Ignition.md](Algorithm_Ignition.md) · [UART_COMMAND_PROTOCOL.md](UART_COMMAND_PROTOCOL.md) · [UART_RECIPE_JSON_PROTOCOL.md](UART_RECIPE_JSON_PROTOCOL.md) · [ENUM_BASED_REFACTORING.md](ENUM_BASED_REFACTORING.md) · [NTC_THERMISTOR_INTEGRATION.md](NTC_THERMISTOR_INTEGRATION.md)

---

## 1. 목적과 범위

1. **ESP32 단품**(I/O 보드 없이)으로 실제 펌웨어를 실행하고, 센서 입력/액추에이터 출력은 PC 모니터 프로그램이 **MQTT 또는 Serial**로 공급·관찰한다.
2. 같은 PC 프로그램이 **운용(operation)** 기능(PLC형 화면, 값 표시, 온도 트렌드, 로그 검토)도 담당한다.
3. 이를 위해 펌웨어의 **부팅 구조, 통신 프로토콜, I/O 계층, 시간 모델, CAN 계층**을 재구성한다.
4. 현재 보드에서 검증 완료된 동작은 유지한다(단계별 실보드 회귀 확인).

범위 밖: ISR 타이밍·CAN 물리 오류·아날로그 회로 특성의 정밀 검증(실보드에서 수행).

---

## 2. 용어

| 용어 | 의미 |
|---|---|
| NORMAL | 실제 하드웨어 드라이버로 동작하는 일반 부팅 모드 |
| SIM | 하드웨어 드라이버 대신 가상 I/O(SimIO)·가상 CAN(VirtualCan)으로 동작하는 부팅 모드 |
| 모니터 | PC 측 시뮬레이션/운용 프로그램 (Python) |
| 링크(Link) | 보드↔모니터 통신 경로. Serial 또는 MQTT |
| 잠금(Lock) | SIM 모드에서 먼저 핸드셰이크한 링크만 사용하는 상태 |
| I/O 이미지 | `ioBoard` + `relayStatus` — 드라이버(또는 SimIO)와 제어 로직이 공유하는 입출력 값 [코드] |
| 공정 시간 | 레시피/조리 진행 시간. 가속 가능 |
| 안전 시간 | 점화기 최대 ON, 과열 지속, 센서 무응답 등 안전 타이머. NORMAL에서 절대 가속 금지 |

---

## 3. 결정 사항 요약

| # | 항목 | 결정 |
|---|---|---|
| D1 | SIM 데이터 채널 | MQTT·Serial 모두 지원. SIM 부팅 후 둘 다 대기 → 먼저 `hello`한 링크로 잠금, 다른 쪽은 미지원 |
| D2 | 모드 전환 주체 | 모니터 명령 → 저장 → 재부팅. NORMAL→SIM, SIM→NORMAL 모두 |
| D3 | 링크 끊김 | 출력 안전 OFF → `LINK_WAIT`로 복귀하여 재잠금 허용 (재부팅 없음) |
| D4 | 전원 재투입 | 항상 NORMAL로 부팅 |
| D5 | 시간 가속 | SIM: 공정·안전 시간 모두 가상화. NORMAL(제품): **공정 시간에만** 선택 적용 |
| D6 | Serial 프로토콜 | 새 **JSON Lines** 프로토콜 추가. 기존 `ba+` 텍스트 명령은 당분간 병행(향후 제거 가능) |
| D7 | 부팅 시 출력 | 모드와 무관하게 부팅 최초 단계에서 전체 출력 OFF 기록 |
| D8 | AP 모드 | **완전 제거**. 네트워크 설정은 Serial(모니터)로 |
| D9 | NORMAL 채널 정책 | Serial·MQTT 명령 동시 수신. **모니터용 상태 스트림은 Serial에서만, 요청 시에만** 전송 |
| D10 | 기존 MQTT Status | 유지(A안) → 동작 확인 후 새 형식(`in`/`out`/`sys`/`evt`)으로 이관 |
| D11 | MQTT 발행 주기 | `in` 기본 333ms, `out` 기본 1000ms, 모니터에서 변경 가능, **NVS 기본값 + 런타임 변경** |
| D12 | Serial 보드레이트 | **921600bps 기본** (NVS 설정값으로 변경 가능). UART HMI는 개발 중이므로 921600에 맞춤 |
| D13 | SIM 보드 ID | 기본 0(MASTER). 명령으로 1~15 지정 시 SIM SLAVE로 재부팅. SIM SLAVE는 Serial 전용 |
| D14 | SIM CAN | CAN 드라이버 미초기화, 실제 버스 송신 없음. CAN 확인·주입 명령은 **잠긴 링크(MQTT/Serial)** 로 요청/응답 |
| D15 | TC 갱신 주기 | 기본 4채널 한 바퀴 1000ms, 설정 가능, **최소 500ms(한 바퀴 기준)** |
| D16 | TCA9534 리셋 대책 | 계획 리셋 전 OFF 명령 후 리셋 + TCA9534 출력 핀 **10kΩ pull-down**(사용자 적용) + 부팅 최초 안전 기록(§5.4) |
| D17 | MASTER→SLAVE 명령 | 본 문서 §12.3에 신규 정의 |
| D18 | 모니터 언어 | Python (PySide6 기반) |
| D19 | TC 이동평균 | 기본 5탭, 명령으로 변경 가능(NVS) |
| D20 | SLAVE 역할 | **CAN으로만 제어되는 원격 I/O**. 제어 알고리즘(Batagota) 미실행. 향후 별도 보드로 설계될 수 있음 → CAN 프로토콜을 보드 독립 인터페이스로 정의 |
| D21 | CAN ID 체계 | **개정 채택**(개발 초기). §12.2 신규 ID 맵 — 전 보드 동시 적용 |

---

## 4. 시스템 구성

```
┌──────────────── ESP32 DevKitC (실제 펌웨어, 단일 바이너리) ─────────────────┐
│  Batagota 상태머신 / Safety / Recipe         ← 모드와 무관하게 동일 코드     │
│  명령 처리 (ba+ 텍스트, JSON 프로토콜)                                      │
│  ───────────────── I/O 이미지 (ioBoard + relayStatus) ─────────────────    │
│  NORMAL: HwIO (I2C/SPI/GPIO 드라이버)      SIM: SimIO (링크로 입출력)       │
│  NORMAL: CAN 드라이버(TWAI)                SIM: VirtualCan (버퍼)          │
│  Link: SerialLink (UART0, USB)  /  MqttLink (Wi-Fi)                        │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ JSON Lines (Serial)  또는  JSON payload (MQTT)
┌──────────────────────────────┴──────────────────────────────────────────────┐
│  모니터 (Python)                                                            │
│  운용: P&ID 화면 / 트렌드 / 로그 검토 / CAN 인스펙터 / 설정·프로비저닝       │
│  시뮬레이션: 플랜트 모델 / 시나리오 / 고장 주입 / 시간 제어(lockstep)         │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 5. 부팅 구조

### 5.1 현재 구조의 문제 [코드]

| # | 문제 | 위치 |
|---|---|---|
| B1 | TCA9534 출력이 소프트웨어 리셋 후에도 유지되는데, 부팅 시 출력 레지스터를 기록하지 않음. `delay(100)`+`delay(1000)` 후에야 I2C 시작 | `setup()`, `TCA9534_Setup()` |
| B2 | AP 모드 `while(true)` 무한 대기 — 제어/안전 감시/Serial 정지. AP 비밀번호 고정(`12345678`) | `WiFiManager::startAPMode()` |
| B3 | Wi-Fi 접속 최대 20초 블로킹 | `WiFiManager::connectToWiFi()` |
| B4 | MQTT 접속 블로킹(`client.connect()` 동기식 [사실]) | `MQTTService::begin()` |

### 5.2 새 부팅 상태머신

```mermaid
stateDiagram-v2
    [*] --> SAFE_OUTPUT
    SAFE_OUTPUT --> MODE_SELECT : 전체 출력 OFF 기록
    MODE_SELECT --> CONFIG_LOAD
    CONFIG_LOAD --> LINK_START
    LINK_START --> IO_START
    IO_START --> RUN
    state RUN {
        [*] --> NORMAL_RUN
        [*] --> LINK_WAIT
        LINK_WAIT --> LINK_LOCKED : 첫 hello (Serial 또는 MQTT)
        LINK_LOCKED --> LINK_WAIT : 링크 타임아웃 (출력 안전 OFF)
    }
```

| 단계 | 내용 | 블로킹 |
|---|---|---|
| **SAFE_OUTPUT** | `Wire.begin()` 직후(지연 없이) TCA9534 0x20/0x21/0x22 Configuration=0xFF, DAC7678 안전값(기존 로직 이동), 내부 DAC·GPO·PWM·부저 OFF. I2C 장치 부재(ESP32 단품) 시 오류만 기록하고 진행 | 수 ms |
| **MODE_SELECT** | 리셋 원인 확인 → 전원 투입이면 NORMAL 강제. 아니면 저장된 boot mode 사용. BOOT 버튼 탈출 확인(§5.5) | 없음 |
| **CONFIG_LOAD** | ConfigManager 로드. 보드 ID: NORMAL=TCA9534(0x21 P0~P3), SIM=저장된 SIM 보드 ID(기본 0) | 없음 |
| **LINK_START** | Serial(921600) JSON 리스너 시작. 네트워크 상태머신 시작(논블로킹): `WiFi.begin()` 후 루프에서 상태 폴링, MQTT 재접속은 백오프. SSID 미설정이면 Wi-Fi 시도 없이 Serial 프로비저닝 대기. **SLAVE(NORMAL/SIM)는 Wi-Fi 미사용**(ADC2 충돌 [사실]) | 없음 |
| **IO_START** | NORMAL: HwIO 초기화(ADS1015, 내부 ADC, GPIO, MAX31856, TWAI). 출력은 **Output 레지스터에 OFF 먼저 기록 → Configuration을 출력으로** 순서 엄수. 백업 이미지(`ioBoardBackup`)를 칩 상태와 일치시킴. SIM: SimIO, VirtualCan | 짧음 |
| **RUN** | 메인 루프: Link 처리 → 네트워크 상태머신 → I/O 읽기 → 제어 → I/O 쓰기 | 금지 |

원칙: **부팅·루프 어디에도 장시간 블로킹 금지.** Serial은 부팅 직후부터 항상 응답한다.

### 5.3 boot mode 저장·전환 규칙

| 항목 | 규칙 |
|---|---|
| 저장 값 | `boot_mode` ∈ {NORMAL, SIM}, `sim_board_id` ∈ {0..15} |
| 저장 위치 | NVS(Preferences) 저장 + 부팅 시 `esp_reset_reason() == ESP_RST_POWERON`이면 NORMAL 강제 [사실: Arduino-ESP32에서 사용 가능]. (대안: `RTC_NOINIT_ATTR` 변수 — 소프트 리셋 유지, 전원 차단 시 소실 [사실]) |
| NORMAL→SIM | `bootmode.set {"mode":"SIM"}` — Serial·MQTT 모두 허용 → 안전 재부팅(§5.4) |
| SIM→NORMAL | 잠긴 링크로 `bootmode.set {"mode":"NORMAL"}` → 안전 재부팅 |
| SIM 보드 ID | `sim.board_id.set {"id":N}` (SIM 모드, 잠긴 링크) → 저장 → 안전 재부팅. N≠0이면 SIM SLAVE → 재부팅 후 Serial만 대기 |
| 표시 | SIM 부팅 시 Serial 배너 `*** SIM MODE ***`, 모든 `sys`/`hello.r`에 `boot_mode` 포함 |

### 5.4 안전 출력 정책 (TCA9534 리셋 비연동 대응)

> **2026-12-04 정정:** I/O 보드의 0x20/0x21/0x22는 TCA9534가 아니라 **PCF8574**다 (fw 2.2.0 드라이버 수정). PCF8574는 레지스터가 없어 보낸 바이트가 그대로 출력이 되므로, 이 문서의 Configuration 레지스터(0xFF) 기록·레지스터 읽기 계획은 그대로 적용하면 안 된다. 전원 투입 시 PCF8574 포트는 HIGH(약한 풀업)로 시작한다.

TCA9534는 ESP32 리셋과 연동되지 않으며(사용자 확인), 전원 차단 시에만 초기화된다. 전원 투입 시 모든 포트는 입력(Configuration=0xFF)으로 시작한다 [사실, 데이터시트 재확인 권장].

| 계층 | 대책 | 막는 상황 |
|---|---|---|
| L1 | **계획 리셋 전 OFF**: `safeRestart()` = 전체 출력 OFF 기록 → `ESP.restart()`. 모든 의도적 재부팅(모드 전환, 설정 변경, 명령 리셋, CAN `SAFE_RESET`)은 반드시 이 경로 | 의도적 재부팅 |
| L2 | **부팅 최초 안전 기록**: SAFE_OUTPUT 단계에서 Configuration=0xFF(전 핀 입력) | 워치독·패닉·브라운아웃·EN 버튼 등 비의도적 리셋 |
| L3 | **H/W pull-down (TCA9534 출력 핀, 사용자 적용)** | 전원 투입 직후, 그리고 L2로 핀이 입력이 된 이후 |

설계 메모:
- TCA9534가 출력을 **구동 중**일 때는 pull-down이 출력을 이기지 못한다. 따라서 **비의도적 리셋 시 L3 단독으로는 효과가 없고, L2가 핀을 입력으로 되돌리는 순간 L3가 작동**한다. L2와 L3는 함께 있어야 의미가 있다.
- L2 방식(입력으로 전환)은 출력 극성과 무관하게 "전원 투입 직후와 동일 상태"를 재현한다.
- 외부 pull-down: **10kΩ** (사용자 적용 예정). 출력 LOW 또는 HIGH 구동 시 추가 전류는 3.3V/10kΩ ≈ 0.33mA로 TCA9534 구동 능력 대비 부담이 작다.
- [확인 필요] TCA9534 입력 상태의 내부 풀업 유무·값을 데이터시트로 확인. 예를 들어 내부 풀업이 100kΩ이라면 입력 상태 핀 전압은 약 3.3×10/110 ≈ 0.3V가 되므로, 릴레이/FET 드라이버가 이 전압에서 확실히 OFF인지 확인한다.
- 남는 위험 구간: 리셋 → 앱 시작(ROM·2차 부트로더) 사이. 펌웨어로는 제거 불가.
- 검증: 릴레이 ON 상태에서 ① `safeRestart` ② EN 버튼 ③ 강제 워치독 각각에 대해 OFF까지 시간 측정(스코프/LED).

### 5.5 BOOT 버튼 탈출

- 앱 시작 후 3초 이내 BOOT(GPIO0)가 2초 이상 눌리면 NORMAL 강제 + boot mode 저장값 NORMAL로 갱신.
- 리셋 순간 GPIO0 LOW는 ROM 다운로드 모드 진입이므로 **판정은 반드시 앱 시작 후** [사실]. 기존 코드도 `PIN_BOOT`(GPIO0)을 `INPUT_PULLUP`으로 사용 중 [코드].

---

## 6. 모드별 채널 정책

| 모드 | Serial 명령 | MQTT 명령 | 모니터 상태 스트림 | 기존 MQTT Status | CAN |
|---|---|---|---|---|---|
| NORMAL MASTER | ✔ | ✔ | **Serial만, 요청 시** (`stream`) | ✔ 유지 → 이후 `in`/`out`/`sys`/`evt`로 이관 | 실제 TWAI |
| NORMAL SLAVE (원격 I/O, 알고리즘 없음) | ✔ | ✘ (Wi-Fi 없음) | Serial만, 요청 시 | ✘ | 실제 TWAI |
| SIM MASTER | 잠긴 링크 하나 | 잠긴 링크 하나 | 잠긴 링크로 지속 전송 | ✘ (SIM에서는 미발행) | VirtualCan |
| SIM SLAVE | ✔ (유일 링크) | ✘ | Serial로 지속 전송 | ✘ | VirtualCan |

### 6.1 SIM 링크 잠금 규칙

1. SIM 부팅 → `LINK_WAIT`: Serial과 MQTT(MASTER만) 모두 `hello` 대기.
2. 유효한 `hello`(프로토콜 버전 일치)를 먼저 받은 링크로 잠금 → `hello.r` 응답.
3. 잠금 후 다른 링크: 입력 무시, 프로토콜 출력 없음.
   - 단, Serial은 ROM 부트 로그·패닉 덤프가 펌웨어 의지와 무관하게 출력된다 [사실]. "미지원"은 **펌웨어가 입력을 무시하고 프로토콜 메시지를 보내지 않음**을 의미한다.
4. 잠긴 링크에서 `link_timeout_ms`(기본 3000) 동안 수신이 없으면: SimIO 출력 안전 OFF → `evt link_lost` → `LINK_WAIT`.
5. 모니터는 잠금 유지를 위해 주기적으로 `ping`(또는 `sim.in`/`sim.step`)을 보낸다.

---

## 7. 메시지 프로토콜

### 7.1 형식: JSON Lines + 공통 봉투

- Serial: **한 줄에 JSON 객체 하나**, `\n` 종료. MQTT: 같은 JSON을 payload로.
- 공통 봉투:

```json
{"v":1,"t":"<type>","id":17,"s":812,"ts":123456,"d":{ }}
```

| 필드 | 필수 | 의미 |
|---|---|---|
| `v` | ✔ | 프로토콜 버전 (현재 1) |
| `t` | ✔ | 메시지 종류 |
| `id` | 요청/응답 | 요청 ID. 응답은 같은 `id`를 돌려줌 |
| `s` | 스트림 | 스트림 순번(유실 감지) |
| `ts` | 보드→PC | 보드 시간(ms). SIM lockstep에서는 가상 시간 |
| `d` | | 본문 |

- 응답 종류는 `<요청 t>.r`, 본문에 `"ok":true|false`, 실패 시 `"err":"<코드>"`.
- **판별 규칙**: `v`와 `t`가 있는 JSON만 프로토콜 메시지로 인정한다. 기존 디버그 JSON 출력(`setDebugJsonPrintEnabled`) [코드]과 구분하기 위함.

### 7.2 전송 계층

**Serial (UART0 = USB)** [코드: 명령 수신은 `Serial`]
- 921600bps 8N1 기본 (D12), NVS `uart_baud`로 변경 가능. 업로드를 921600으로 사용 중이므로 이 보드의 USB-UART 칩은 해당 속도를 지원한다 [코드: `upload_speed`]. 개발 중인 UART HMI도 921600에 맞춘다.
- 줄 판별: `{`로 시작 → JSON 프로토콜 / `ba+`로 시작 → 기존 텍스트 명령 [코드] / 그 외 → 무시.
- 수신 줄 최대 길이: 현재 `UART_BUFFER_SIZE 1024` [코드]. 프로토콜 메시지는 **1KB 미만**을 원칙으로 하고, 필요 시 버퍼를 2KB로 확장.
- 모니터는 포트 오픈 시 **DTR/RTS 비활성 고정**(자동 리셋 방지) [사실, `platformio.ini`의 `monitor_dtr/rts=0`과 동일 이유].
- ESP32 ROM 부트 로그는 115200bps로 출력되므로 921600 수신 시 깨진 문자로 보인다 [사실]. 모니터와 HMI는 JSON/`ba+` 형식이 아닌 줄을 무시한다.

**MQTT** [코드: 토픽은 `BAGO/<mode><no>/...`]

| 토픽 | 방향 | 용도 |
|---|---|---|
| `BAGO/<mode><no>/Status`, `/Log`, `/Cmd` | 기존 | **변경 없음** (D10) |
| `BAGO/<mode><no>/req` | PC→보드 | 새 JSON 프로토콜 요청 (명령, `sim.in`, `sim.step`, `can.*`) |
| `BAGO/<mode><no>/rsp` | 보드→PC | 새 JSON 프로토콜 응답 |
| `BAGO/<mode><no>/in` | 보드→PC | 입력 스트림 (§8) |
| `BAGO/<mode><no>/out` | 보드→PC | 출력·상태 스트림 (§8) |
| `BAGO/<mode><no>/sys` | 보드→PC | 시스템 정보 (retain) |
| `BAGO/<mode><no>/evt` | 보드→PC | 이벤트 |

- PubSubClient는 QoS 0 발행만 지원 [사실] → 유실 가능, `s`로 감지.
- 버퍼 `setBufferSize(4096)` [코드] — 메시지 크기 여유 충분.

### 7.3 메시지 목록

| t | 방향 | NORMAL | SIM | 링크 제한 | 내용 |
|---|---|---|---|---|---|
| `hello` / `hello.r` | PC↔보드 | ✔ | ✔ (잠금 트리거) | | 버전·역할·boot mode 교환 |
| `ping` / `ping.r` | PC↔보드 | ✔ | ✔ | | 생존 확인, 잠금 유지 |
| `bootmode.set` | PC→보드 | ✔ | ✔ | | `{"mode":"SIM"\|"NORMAL"}` → 안전 재부팅 |
| `sim.board_id.set` | PC→보드 | ✘ | ✔ | | `{"id":0..15}` → 안전 재부팅 |
| `stream` | PC→보드 | ✔ (Serial만) | ✔ | | `{"in":true,"out":true,"sys":true,"status":true}` 구독 on/off. `status` = 기존 디버그 JSON(1초) on/off |
| `cfg.rate.get/set` | PC→보드 | ✔ | ✔ | | `{"in_ms":333,"out_ms":1000}`, `"save":true`면 NVS |
| `cfg.tc.get/set` | PC→보드 | ✔ | ✔ | | `{"scan_ms":1000,"avg_n":5}` (한 바퀴 최소 500ms, 이동평균 1~16탭), `"save":true`면 NVS |
| `cfg.uart.set` | PC→보드 | ✔ | ✔ | Serial 전용 | `{"baud":921600}` → NVS 저장, 재부팅 후 적용 |
| `cfg.net.get/set` | PC→보드 | ✔ | ✔ | **Serial 전용** | SSID/비밀번호/브로커/포트/MQTT ID·PW/모드·번호. 비밀번호는 get 응답에 포함 안 함 |
| `wifi.scan` / `.r` | PC→보드 | ✔ | ✔ | Serial 전용 | 보드가 보이는 SSID·RSSI 목록(2.4GHz만 [사실]) |
| `reset` | PC→보드 | ✔ | ✔ | | 안전 재부팅 (L1) |
| `cmd` | PC→보드 | ✔ | ✔ | | 기존 명령 체계 래핑: `{"line":"ba+..."}` (이관 기간용) |
| `sim.in` | PC→보드 | ✘ | ✔ (실시간 모드) | | 가상 센서값 (§10) |
| `sim.step` / `.r` | PC→보드 | ✘ | ✔ (lockstep) | | 가상 시간 진행 + 센서값 → 출력 응답 (§11) |
| `sim.time.set` | PC→보드 | ✘ | ✔ | | `{"mode":"realtime"\|"lockstep"}` |
| `sys` | 보드→PC | ✔ | ✔ | | 시스템 정보 |
| `in` / `out` | 보드→PC | ✔ | ✔ | | 입력/출력 스트림 (§8) |
| `evt` | 보드→PC | ✔ | ✔ | | 상태 전이, 에러 발생/해제, 링크 이벤트 |
| `log` | 보드→PC | ✔ | ✔ | | 프레임화된 로그 (§15 Log 모듈) |
| `can.*` | PC↔보드 | §12.5 | §12.5 | | CAN 확인·주입·명령 |

### 7.4 오류 코드 (`err`)

| 코드 | 의미 |
|---|---|
| `BAD_JSON` | 파싱 실패 (응답 불가 시 무시) |
| `BAD_VERSION` | `v` 불일치 |
| `UNKNOWN_TYPE` | 알 수 없는 `t` |
| `BAD_ARG` | 인자 누락/범위 초과 |
| `NOT_ALLOWED` | 현재 모드/링크에서 허용되지 않음 (예: NORMAL에서 `can.rx.inject`, MQTT로 `cfg.net.set`) |
| `NOT_LOCKED` | SIM에서 잠금 전 요청 |
| `BUSY` | 처리 중 |

---

## 8. 상태 발행 개편 (`in` / `out` / `sys` / `evt`)

| 구분 | 기본 주기 | 범위 | 내용 |
|---|---|---|---|
| `in` | 333ms | 100ms 이상 | 입력: TC, 외부 ADC, 내부 온도, GPI, 주파수 |
| `out` | 1000ms | 200ms 이상 | 출력·상태: 릴레이/FET/LED/GPO 비트마스크, DAC, PWM, 상태 번호, 점화기 상태, 에러 코드 |
| `sys` | 접속·변경·요청 시 | — | 빌드, 보드 ID, boot mode, 설정, RSSI, 가동 시간, 현재 주기 |
| `evt` | 즉시 | — | 상태 전이·에러 — 주기 샘플링으로 놓치는 순간 이벤트 보완 |

**`in` 예시 (짧은 키, 정수 스케일)**
```json
{"v":1,"t":"in","s":812,"ts":123456,"d":{"tc":[2153,1987,0,0],"ea":[1250,830,0,0,0,0,0,0],"it":[251,250,0,0,0,0],"gi":1,"fq":[0,0]}}
```

| 키 | 의미 | 단위 |
|---|---|---|
| `tc` | 열전대 4ch (`ioBoard.TC_average`, `avg_n`탭 이동평균) | 0.1℃ (int16) |
| `ea` | 외부 ADC 8ch (`ads1015_adc`) | mV |
| `it` | 내부 온도 6ch (`temperature`) | 0.1℃ |
| `gi` | GPI 비트마스크 | bit0~1 |
| `fq` | 입력 주파수 2ch | Hz |

**`out` 예시**
```json
{"v":1,"t":"out","s":271,"ts":123456,"d":{"st":2001,"ig":"ONG","err":0,"rl":5,"fe":3,"ld":0,"go":0,"pw":[0,0],"dx":[0,0,0,0,0,0,0,0],"di":[0,0]}}
```

| 키 | 의미 |
|---|---|
| `st` | Batagota 상태 번호 (MainState×1000 + Sub) [코드] |
| `ig` | 점화기 상태 (`OFF`/`ONG`/`ON`/`OFG`) |
| `err` | 에러 코드 ([ErrorCode.h](src/ErrorCode.h)) |
| `rl` / `fe` / `ld` / `go` | 릴레이 8 / FET 8 / LED 4 / GPO 2 비트마스크 |
| `pw` | PWM 2ch (0~255) |
| `dx` | DAC7678 목표값 8ch (`dac7678_target`) |
| `di` | 내부 DAC 2ch (`ioBoard.dac`) |

검토 사항:
- **TC는 한 바퀴(기본 1초)마다 갱신되고 이동평균(기본 5탭)이 걸린다** [코드: `Get_MAX31856_Data()`가 호출당 1채널]. 기본값에서 계단 응답이 완전히 반영되기까지 약 5초. `in`을 333ms로 보내도 TC는 반복값이 많다. 빠른 감시 효과는 ADS1015·내부 ADC(100ms 갱신 [코드])에서 나타난다.
- 제어 판단은 `stateUpdate` 1초 주기 [코드] — 빠른 발행은 감시 목적이다.
- MQTT `publish`는 동기식 [사실] — 발행 횟수 증가 시 루프 지연 가능. [확인 필요] 발행 1회 소요시간 측정.
- 새 메시지는 고정 버퍼/ArduinoJson으로 생성(기존 `String` 연결 방식은 힙 단편화 우려 [코드]).

**모니터 측 처리**
- 화면: 패킷 수신 즉시 갱신.
- 로그: 수신값을 "최신값 캐시"에 저장 → **1초 타이머가 그 시점 최신값으로 1행 기록**. 각 값의 수신 시각(age)을 함께 저장하여 통신 끊김 시 오래된 값 기록을 구분.
- 향후: 수신 패킷 전수 저장하는 "고속 캡처" 옵션.

---

## 9. 네트워크 설정 (AP 제거, Serial 프로비저닝)

| 항목 | 내용 |
|---|---|
| 설정 경로 | Serial `cfg.net.set` 전용. MQTT로 네트워크 설정 변경 금지(오설정 시 원격 복구 불가) |
| 반영 | 저장 후 **네트워크 상태머신만 재시작**(재부팅 불필요) |
| 2.4GHz 제한 | ESP32-WROOM은 2.4GHz만 지원 [사실]. PC가 5GHz에 연결돼 있으면 그 SSID는 사용 불가 |
| SSID 선택 | `wifi.scan`으로 **보드가 실제로 보는** SSID 목록을 받아 선택 |
| 비밀번호 | PC 저장 프로필에서 가져오기(Windows `netsh wlan show profile name="<SSID>" key=clear`, 권한 필요 가능 [확인 필요]) 또는 수동 입력 |
| 인증 방식 | WPA2-PSK만 지원 (현재 `WiFi.begin(ssid, password)` [코드]). WPA2-Enterprise 미지원 |
| PC 브로커 | Mosquitto 2.x는 기본적으로 localhost만 수신 [사실] → `listener 1883 0.0.0.0` 설정 및 인증 설정, Windows 방화벽 1883 인바운드 허용 필요 |
| 보안 | 비밀번호는 응답·로그·`sys`에 절대 포함하지 않음 |
| 제거 대상 | `WiFiManager::startAPMode()`, 웹서버 핸들러, `PIN_BOOT` LOW 시 AP 진입 로직 [코드] |

---

## 10. 시뮬레이션 I/O (SimIO)

- 경계: **I/O 이미지**(`ioBoard`, `relayStatus`) [코드]. 제어 로직은 수정하지 않는다.
- 현재 100ms/250ms 드라이버 블록(`ads1015Manager.updateData`, `readInternalADC`, `readGPIOInputs`, `updateGPIOOutputs`, `dac7678Manager.updateOutputs`, `TCA9534_Update`, `Get_MAX31856_Data`)이 `mcu_only_flag`로 감싸져 있다 [코드: 현재 항상 false]. 이 블록을 `io.readInputs()` / `io.writeOutputs()`로 정리하고, NORMAL=HwIO, SIM=SimIO로 분기한다.

| SimIO 동작 | 내용 |
|---|---|
| readInputs | 최근 `sim.in`/`sim.step` 값으로 `ioBoard.TC_average`, `ads1015_adc`, `temperature`, `gpi`, `freq` 채움 |
| writeOutputs | 하드웨어 기록 없음. 출력값은 `out` 스트림/`sim.step.r`로 보고 |
| 입력 무응답 | `sim_input_timeout_ms`(기본 2000) 초과 시 입력을 "무효"로 표시 → 실제 센서 무응답 안전 로직 검증에 사용 |
| SIM 부팅 시 건너뜀 | I2C 스캔·ADS/TCA/DAC 초기화(단 SAFE_OUTPUT은 수행), MAX31856/MUX, TWAI |

`sim.in` 예시:
```json
{"v":1,"t":"sim.in","d":{"tc":[2153,1987,250,248],"ea":[1250,830,0,0,0,0,0,0],"it":[251,250,0,0,0,0],"gi":0,"fq":[0,0]}}
```

---

## 11. 시간 모델

### 11.1 시계 분리

| 시계 | NORMAL | SIM (realtime) | SIM (lockstep) |
|---|---|---|---|
| 안전 시간 | 실제 시간 (가속 금지) | 실제 시간 | 가상 시간 |
| 공정 시간 | 실제 × k (k 기본 1, 제품에서 선택 사용) | 실제 × k | 가상 시간 |
| 통신 시간 (CAN 지연·타임아웃) | 실제 시간 | 실제 시간 | 가상 시간 |
| 링크 타임아웃 (PC↔보드) | 실제 시간 | 실제 시간 | **실제 시간** |

- 현재 `batagota.cpp`에서 `millis()` 직접 호출 23곳 [코드], CAN 처리부에도 다수 [코드]. 이를 `Clock` 모듈(시계 종류별 함수)로 일원화한다.
- 각 타이머를 공정/안전으로 분류하는 작업은 구현 단계에서 목록화한다. 예: 레시피 조리 시간 → 공정, 점화기 확정/과열 지속/점화 타임아웃 → 안전.

### 11.2 가속은 "배율 곱하기"가 아니라 "tick 반복"

- 시계값에 배율만 곱하면 1초 `stateUpdate` 1회가 가상 수십 초가 되어 점화 확정(5s)·변화율 계산(500ms) 등이 깨진다.
- **lockstep**: 모니터가 `sim.step {"dt_ms":1000,"in":{...}}` 전송 → 보드는 해당 구간의 10ms/100ms/1s tick을 가상 시간으로 순서대로 실행 → `sim.step.r`로 출력·상태 응답.
  - 결정적·재현 가능, 링크 지연과 무관.
  - 속도 = 링크 왕복 + 보드 계산 시간으로 결정. [확인 필요] 실제 배속 측정.
- **realtime**: 보드는 실제 시간으로 동작, 모니터는 `sim.in`을 주기적으로 송신. 데모·통합 확인용.

---

## 12. CAN

### 12.1 현재 프로토콜 정리 [코드]

| 항목 | 내용 |
|---|---|
| 드라이버 | ESP32 TWAI, 500kbps, TX=GPIO22, RX=GPIO21, 필터 ACCEPT_ALL, **표준 11-bit ID**(`flags=0`) |
| 활성화 | `g_canCommEnabled`(NVS `batagota/can_en`, 기본 비활성) |
| MASTER 송신 | 1초마다 센서 패킷을 ID `0x100`~`0x109`(10프레임, 10ms 간격)로 송신 |
| SLAVE 송신 | 이전 보드(ID−1) 데이터 수신 후 50ms 뒤 `0x100 + ID×0x100` ~ `+9` 송신 (현재 규칙 — §12.2.1에서 개정) |
| MASTER 실패 처리 | 한 주기 SLAVE 응답 없음 → 실패 +1, **10회 연속 → 송신 중지, 30초 후 재시도**, 응답 감지 시 즉시 재개 |
| TX 실패 | 연속 10회 → CAN 자동 비활성 + NVS 저장 |
| MASTER의 SLAVE 데이터 사용 | MQTT Status에 SLAVE 항목 포함 [코드: `MQTTService.cpp`의 `slaveData[]`] |

**센서 패킷 `CANSensorPacket_t` 필드 맵** (`#pragma pack(1)`, 리틀엔디언, 실제 크기 **78바이트**)
프레임 k(ID = base+k)는 패킷 바이트 `8k ~ 8k+7`을 싣는다. 위치 = `프레임:바이트` = `offset/8 : offset%8`.

| offset | 크기 | 필드 | 타입 | 시작 위치 | 변환 |
|---|---|---|---|---|---|
| 0 | 1 | board_id | u8 | F0:0 | |
| 1 | 1 | packet_type | u8 | F0:1 | 0=센서, 1=제어(현재 수신측 거부) |
| 2 | 1 | sequence | u8 | F0:2 | 0~255 순환 |
| 3 | 1 | data_length | u8 | F0:3 | 78−4 = 74 |
| 4 | 1 | fet_status | u8 | F0:4 | bit i = FET i (0=`FET_FAN_AIR`, 1=`FET_FAN_SMOGE`, …) |
| 5 | 16 | internal_adc[8] | u16×8 | F0:5 | V×4095/3.3 (ch6·7=0) |
| 21 | 16 | external_adc[8] | u16×8 | F2:5 | V×4095/5.0 |
| 37 | 4 | internal_dac[2] | u16×2 | F4:5 | `ioBoard.dac[i]` |
| 41 | 16 | external_dac[8] | u16×8 | F5:1 | `dac7678_target[i]` |
| 57 | 1 | gpio_input | u8 | F7:1 | bit0~1 |
| 58 | 1 | gpio_output | u8 | F7:2 | bit0~1 |
| 59 | 4 | input_freq[2] | u16×2 | F7:3 | Hz |
| 63 | 2 | output_pwm[2] | u8×2 | F7:7 | 0~255 |
| 65 | 8 | thermocouple[4] | i16×4 | F8:1 | 0.1℃, ±12000 제한 (0=NEAR_IGNITOR, 1=FAR_IGNITOR, 2=FRONT_OVEN, 3=BACK_OVEN) |
| 73 | 4 | build_timestamp | u32 | F9:1 | year(12)·month(4)·day(5)·hour(5)·minute(6) 비트 패킹 |
| 77 | 1 | checksum | u8 | F9:5 | 바이트 0~76 XOR |
| 78 | 2 | (패킷 외) | — | F9:6 | §12.2 K6 |

### 12.2 검토 중 발견한 문제 (구현 시 처리)

| # | 문제 | 근거 | 영향 / 제안 |
|---|---|---|---|
| K4 | **보드 ID 7 이상은 11-bit ID 범위 초과**: `0x100 + 7×0x100 = 0x800` > `0x7FF` | [코드] 표준 프레임(`flags=0`) | **§12.2.1 신규 ID 맵으로 해결** |
| K5 | **SLAVE 수신측이 MASTER 프레임 `0x109`를 버림**: 수신 범위가 `0x100~0x108` | [코드] `processCAN_RX_Interrupt()` | 체크섬이 있는 마지막 프레임 미수신 → MASTER 패킷 미완성 가능. **§12.2.1 수신 판정 규칙으로 해결** |
| K6 | 마지막 프레임 바이트 6~7에 패킷 밖 메모리 값이 실림 | [코드] 80바이트 기준 `memcpy`, 패킷은 78바이트 | 패킷 외 바이트는 `0x00`으로 채운다(§12.2.1) |
| K7 | 주석 불일치: "총 76바이트"(실제 78), "DAC 18바이트"(실제 20), `maxAllowedId` 미사용 | [코드] | 문서·주석 정리 |
| K8 | `processCANCommands()` MASTER 분기는 처리 완료 표시만, **SLAVE 분기는 비어 있음**. `packet_type=1`은 수신 시 거부 | [코드] | §12.3 신규 명령 프로토콜로 구현 |
| K9 | SLAVE에서도 `batagota.stateUpdate()`가 무조건 실행되어 출력을 기록 | [코드] `loop()` | **SLAVE는 알고리즘 미실행(D20)** — §12.3.5 |
| K11 | `CANRxBoardData::rxBuffer[72]` < 패킷 80바이트 | [코드] | 사용 여부 확인 후 제거 또는 크기 수정 [확인 필요] |

#### 12.2.1 개정 CAN ID 맵 (D21, 11-bit 표준 프레임)

| ID 범위 | 방향 | 용도 |
|---|---|---|
| `0x080` | MASTER → 전체 | 브로드캐스트 명령 (§12.3) |
| `0x081`~`0x08F` | MASTER → SLAVE n | 개별 명령 (§12.3) |
| `0x0C1`~`0x0CF` | SLAVE n → MASTER | 명령 ACK (§12.3) |
| `0x100`~`0x109` | MASTER → 전체 | MASTER 센서 패킷 (보드 0) |
| `0x110 + (n−1)×0x10` ~ `+9` | SLAVE n → 전체 | SLAVE n 센서 패킷 (n=1~15 → `0x110`~`0x1F9`) |

- 공식: 센서 패킷 기본 ID = `0x100 + 보드ID × 0x10`, 프레임 k(0~9) ID = 기본 ID + k. 최댓값 `0x1F9` < `0x7FF`.
- 수신 판정: `0x100 ≤ id ≤ 0x1FF`이면 `보드ID = (id − 0x100) >> 4`, `k = id & 0x0F`, **k ≤ 9일 때만 유효**(K5 해결). `0x080~0x08F`, `0x0C1~0x0CF`는 명령/ACK 처리로 먼저 분기.
- 우선순위(낮은 ID 우선 [사실]): 명령 > ACK > MASTER 데이터 > SLAVE 데이터(번호 순).
- 패킷 80바이트 중 78~79번째 바이트는 `0x00`(예약). 체크섬 범위는 기존과 동일(바이트 0~76).
- 기존 ID 맵(`0x100 + ID×0x100`)과 호환되지 않으므로 **MASTER·SLAVE 펌웨어를 동시에 업데이트**한다(개발 초기라 허용, D21).
- SLAVE가 별도 보드로 설계될 경우에도 본 절과 §12.1 필드 맵, §12.3을 **보드 독립 인터페이스 규격**으로 사용한다(D20).

### 12.3 MASTER → SLAVE 명령 프로토콜 (신규)

설계 원칙: 기존 센서 패킷(다중 프레임)과 분리된 **단일 프레임(8바이트) 명령 + 단일 프레임 ACK**. 지연이 짧고, 재전송·중복 판정이 단순하다.

#### 12.3.1 CAN ID 할당 (11-bit, 기존 데이터보다 높은 우선순위)

| ID | 방향 | 용도 |
|---|---|---|
| `0x080` | MASTER → 전체 | 브로드캐스트 명령 (ACK 없음) |
| `0x081`~`0x08F` | MASTER → SLAVE n (n=1~15) | 개별 명령 |
| `0x0C1`~`0x0CF` | SLAVE n → MASTER | ACK |

- CAN은 ID가 낮을수록 중재 우선순위가 높다 [사실] → 명령/ACK가 센서 데이터(`0x100`~)보다 우선.
- 현재 수신 처리는 범위 밖 ID를 조기 반환하므로 [코드], 명령/ACK 분기를 그 앞에 추가해야 한다.
- 전체 ID 맵은 §12.2.1 참조.

#### 12.3.2 프레임 구조 (DLC 8)

**명령 프레임**

| byte | 0 | 1 | 2~6 | 7 |
|---|---|---|---|---|
| 내용 | cmd | seq (0~255) | 인자 (5바이트) | XOR(byte0~6) |

**ACK 프레임**

| byte | 0 | 1 | 2 | 3~6 | 7 |
|---|---|---|---|---|---|
| 내용 | cmd | seq | result | 데이터 (4바이트) | XOR(byte0~6) |

#### 12.3.3 명령 목록 (MASTER 출력 구성 기준)

| cmd | 이름 | 인자 (byte2~) | ACK 데이터 | 브로드캐스트 |
|---|---|---|---|---|
| `0x01` | PING | — | build_timestamp (u32) | ✘ |
| `0x02` | REQUEST_DATA | — | — (이어서 센서 패킷 즉시 송신) | ✘ |
| `0x10` | SET_RELAY | mask(u8), value(u8) | 적용 후 릴레이 상태(u8) | ✔ |
| `0x11` | SET_FET | mask(u8), value(u8) | 적용 후 FET 상태(u8) | ✔ |
| `0x12` | SET_LED | mask(u8, bit0~3), value(u8) | 적용 후 LED 상태 | ✔ |
| `0x13` | SET_GPO | mask(u8, bit0~1), value(u8) | 적용 후 GPO 상태 | ✔ |
| `0x14` | SET_PWM | ch(0~1), duty(u8) | 적용값 | ✘ |
| `0x15` | SET_EXT_DAC | ch(0~7), value(u16 LE, 0~4095) | 적용값 | ✘ |
| `0x16` | SET_INT_DAC | ch(0~1), value(u16 LE) | 적용값 | ✘ |
| `0x20` | ALL_OUTPUT_OFF | — | — | ✔ |
| `0x21` | SET_FAILSAFE_TIMEOUT | timeout_ms(u16 LE, 1000~60000) | 적용값 | ✔ |
| `0x30` | SAFE_RESET | — | (ACK 후 `safeRestart`) | ✘ |

- 릴레이/FET 비트 정의는 enum 순서를 따른다 [코드: `RelayOutputChannel`, `FETOutputChannel`].
- [확인 필요] `SET_INT_DAC` 값 범위는 현재 `ioBoard.dac`/`updateInternalDAC()` 정의에 맞춘다(ESP32 내장 DAC는 8-bit [사실]).
- mask 방식: mask 비트가 1인 채널만 value 비트로 변경 → 다른 채널 상태를 덮어쓰지 않음.

**result 코드**

| 값 | 의미 |
|---|---|
| 0 | OK |
| 1 | UNKNOWN_CMD |
| 2 | BAD_ARG |
| 3 | BAD_CHECKSUM |
| 4 | NOT_ALLOWED (출력 소유권 등) |
| 5 | BUSY |

#### 12.3.4 동작 규칙

1. MASTER는 개별 명령 송신 후 **100ms 내 ACK** 대기, 미수신 시 **최대 3회 재전송**(같은 seq). 최종 실패 시 `evt can_cmd_fail`.
2. SLAVE는 직전과 같은 seq의 같은 cmd를 받으면 **재실행하지 않고 ACK만 재송신**(중복 방지).
3. 브로드캐스트(`0x080`)는 ACK 없음. 확인이 필요하면 이후 개별 PING/REQUEST_DATA로 확인.
4. **SLAVE 페일세이프**: MASTER 프레임(`0x080`, 자기 번호 `0x08n`, 또는 `0x100~0x109`)이 `failsafe_timeout_ms`(기본 3000, NVS) 동안 없으면 **ALL_OUTPUT_OFF** 수행 + 상태 유지(다음 명령까지).
5. 체크섬 불일치 프레임은 ACK `BAD_CHECKSUM`.

#### 12.3.5 SLAVE 역할과 출력 소유권 (D20, K9 대응)

- **SLAVE는 CAN으로만 제어되는 원격 I/O 보드다.** 제어 알고리즘(`Batagota` 상태머신·자동 제어)을 실행하지 않는다.
- 출력 소유권은 전적으로 MASTER에 있다. SLAVE 출력은 §12.3 명령과 페일세이프(ALL_OUTPUT_OFF)로만 바뀐다.
- SLAVE가 하는 일: 입력 측정(ADC·TC·GPI·주파수) → 센서 패킷 송신, 명령 수신 → 출력 적용 → ACK, 페일세이프 감시.
- 펌웨어 구현: 보드 ID ≠ 0이면 `batagota.init/stateInit/stateUpdate` 호출을 생략하고 `RemoteIoRole`만 실행. (SLAVE 코드는 향후 삭제 또는 별도 보드로 이관 가능하도록 `role/remote_io/` 모듈로 격리)

#### 12.3.6 명령 발생원

- 모니터 → MASTER: `can.cmd` (JSON) → MASTER가 CAN 명령 송신 → ACK 결과를 `can.cmd.r`로 응답.
- MASTER 내부 로직(향후): 같은 API(`CanCommand::send(target, cmd, args)`) 사용.

```json
{"v":1,"t":"can.cmd","id":5,"d":{"to":2,"cmd":"SET_RELAY","mask":4,"value":4}}
{"v":1,"t":"can.cmd.r","id":5,"d":{"ok":true,"result":0,"data":"04000000","retries":0}}
```

### 12.4 VirtualCan (SIM)

| | SIM MASTER | SIM SLAVE |
|---|---|---|
| CAN 드라이버 | 초기화 안 함, 버스 송신 없음 | 동일 |
| 송신 | VirtualCan TX 버퍼(링 버퍼)에 저장 | 동일 |
| 수신 | `can.rx.inject`로 주입 → **기존 수신 처리 함수와 같은 경로** | 동일 |
| 링크 | 잠긴 링크 (MQTT 또는 Serial) | Serial |
| 타이밍 | lockstep 시 통신 시간도 가상화(§11) | 동일 |

검증 범위 메모:
- 패킷 분할/조립, 순차 송신, 타임아웃, 실패/중지 로직, 명령/ACK 처리 → **실제 코드 그대로 검증됨**.
- ISR 경로·경쟁 상태·버스 오류(ACK 실패, 버스오프, 중재)는 검증 대상 아님 → 필요 시 `can.err.inject`로 오류 이벤트 주입.
- SIM MASTER에서 SLAVE 응답을 주입하지 않으면 약 10초 후 송신 중지 상태 진입 — **실제와 동일한 동작**. 정상 흐름 시험 시 모니터의 "SLAVE 응답 자동 주입" 옵션 사용.

### 12.5 CAN 확인·주입 명령

| t | NORMAL | SIM | 내용 |
|---|---|---|---|
| `can.tx.get` | ✔ 실제 송신 프레임 | ✔ 가상 TX 버퍼 | 최근 송신 패킷/프레임 (보드별, 최근 N개) |
| `can.rx.get` | ✔ 실제 수신 프레임 | ✔ 주입 프레임 | 최근 수신 패킷/프레임 (보드별) |
| `can.status` | ✔ | ✔ | enable, 실패 카운트, 중지 여부, SLAVE별 응답, TX 실패 카운트 |
| `can.cmd` | ✔ (MASTER) | ✔ (MASTER, 가상 TX) | §12.3.6 |
| `can.rx.inject` | **✘ NOT_ALLOWED** | ✔ | 가상 수신 프레임 주입 (실장비 오동작 방지 위해 NORMAL 금지) |
| `can.err.inject` | ✘ | ✔ | 버스 오류 이벤트 주입 |

- 확인 명령(`get`, `status`)은 버퍼를 읽기만 하며 동작에 영향 없음.
- 기본은 요청/응답. 자동 푸시는 하지 않음(향후 옵션).

```json
{"v":1,"t":"can.tx.get","id":9,"d":{"board":0,"count":1}}
{"v":1,"t":"can.tx.get.r","id":9,"d":{"ok":true,"packets":[{"base":"0x100","ts":123000,"frames":[
  {"id":"0x100","dlc":8,"data":"0000254A03FF0F00"}, "..."]}]}}
```

- 모니터 CAN 인스펙터: 프레임 → 패킷 재조립 → §12.1 필드 맵으로 **CAN ID → 바이트 → 비트** 트리 표시, 체크섬 검증 결과 표시.

---

## 13. TC 측정 주기

| 항목 | 값 |
|---|---|
| 설정 키 | `tc_scan_ms` (NVS) — **4채널 한 바퀴** 시간 |
| 기본 / 최소 | 1000ms / 500ms (아날로그 스위칭 시간 제약, 사용자 확인) |
| 채널 전환 간격 | `tc_scan_ms / 4` (기본 250ms, 최소 125ms) [코드: 현재 250ms 주기·호출당 1채널] |
| 이동평균 | 설정 키 `tc_avg_n` (NVS), **기본 5탭**, 범위 1~16 (D19). 현재 버퍼는 `TC_buffer[4][5]` 고정 [코드] → 최대 16탭 버퍼로 확장, 변경 시 버퍼 초기화 |
| 명령 | `cfg.tc.get/set` (`scan_ms`, `avg_n`) |

[확인 필요] 채널 전환 후 MAX31856 변환 완료까지의 시간이 전환 간격보다 짧은지(최소값 설정 근거).

---

## 14. 모니터 프로그램 (Python)

### 14.1 기술 구성

| 기능 | 구성 | 비고 |
|---|---|---|
| GUI | PySide6 (Qt, LGPL) | PyQt6는 GPL/상용 — 배포 시 PySide6 권장 |
| P&ID(PLC형) 화면 | `QGraphicsView` + SVG 심볼 | 산업용 심볼 위젯은 기본 제공 안 됨 → 밸브·펌프·히터·팬·게이지 심볼 라이브러리 자체 제작 |
| 트렌드 | pyqtgraph | |
| 통신 | paho-mqtt, pyserial (DTR/RTS 제어) | |
| 저장·검토 | SQLite + CSV 내보내기, 분석 pandas | |
| 배포 | PyInstaller | 실행 파일 수십~100MB대 |

### 14.2 구조 (UI와 코어 분리)

```
monitor/
 ├─ core/
 │   ├─ link/        serial_link.py, mqtt_link.py  (동일 인터페이스)
 │   ├─ protocol.py  봉투·메시지 생성/파싱, 요청-응답 매칭(id), 순번 감시(s)
 │   ├─ cache.py     최신값 캐시 (값 + 수신시각)
 │   ├─ recorder.py  1초 스냅샷 로거 (SQLite), 고속 캡처(옵션)
 │   ├─ can_codec.py §12.1 필드 맵 기반 패킷 재조립·해석, §12.3 명령 인코딩
 │   ├─ plant/       플랜트 모델 (파라미터 편집 가능)
 │   └─ scenario/    시나리오 실행·고장 주입·판정
 ├─ ui/
 │   ├─ operation    P&ID 화면, 값 표시
 │   ├─ trend        시간 기반 온도/ADC 그래프
 │   ├─ logview      로그 검토(기간 선택, 필터, 그래프 재생)
 │   ├─ can_inspector CAN ID→바이트→비트
 │   ├─ simulation   시간 모드(realtime/lockstep), 배속, 플랜트 파라미터, 시나리오
 │   └─ settings     링크 선택, 네트워크 프로비저닝(Serial), boot mode, 발행 주기, TC 주기
 └─ headless/        UI 없이 시나리오 자동 실행 (회귀 테스트)
```

### 14.3 플랜트 모델 (초기)

- 실측 로그 없음 → **파라미터형 단순 모델**로 시작: 연소 상태(점화기·펠릿·공기) → 화력 → 1차 지연 + 무응답 시간 형태의 온도 응답, TC_NEAR/TC_FAR 서로 다른 지연, 연기 ADC 전압 모델.
- 초기 파라미터는 추정치 → **이 단계 시뮬레이션은 로직 검증용이며 성능 검증용이 아니다.**
- 실측 데이터 수집 후: 운용 모드 기록(동일 스키마)으로 파라미터 보정, 재생(replay) 기능 추가. 재생은 개루프(출력 변화에 센서가 반응하지 않음)임을 UI에 명시.

### 14.4 초기 시나리오 후보

| 시나리오 | 확인 항목 |
|---|---|
| 정상 점화 → HEAT | FIRE→HEAT 전이 시간, 점화기 OFF 타이밍 |
| 점화 실패 | 재시도·타임아웃·에러 래치 ([Algorithm_Ignition.md](Algorithm_Ignition.md)) |
| 화염 소실 | ASSIST 펄스, REKINDLE, 재시도 한계 |
| 정상 점화 중 급상승(≥2℃/s 10초) | 과열 오판 여부 (현재 과열 상승률 기준 = 불안정 패턴 기준) |
| TC 단선/무응답 | 안전 정지 |
| 링크 끊김 | 출력 안전 OFF, 재잠금 |
| CAN SLAVE 무응답 | 10회 실패 → 중지 → 30초 재시도 |
| CAN 명령 재전송/중복 | seq 중복 처리, 페일세이프 타임아웃 |

---

## 15. 펌웨어 구조 개편

### 15.1 목표 구조

```
src/
 ├─ main.cpp              setup()=부팅 상태머신 호출, loop()=스케줄러
 ├─ boot/                 BootMode (NVS/리셋 원인/BOOT 버튼), SafeOutput, safeRestart
 ├─ io/                   IoImage, HwIO, SimIO
 ├─ drivers/              IOExpander, DAC7678, ADS1015, Thermocouple(MAX31856+MUX), InternalIO, Indicator(부저/LED)
 ├─ comm/
 │   ├─ link/             Link, SerialLink, MqttLink, LinkManager(잠금)
 │   ├─ protocol/         JSON 봉투, 메시지 디스패처
 │   ├─ legacy/           UartTextCommand(ba+), MqttCmdTopic (이관 기간)
 │   ├─ can/              CanService(TWAI)/VirtualCan, CanPacketCodec, CanComm(MASTER/SLAVE), CanCommand
 │   └─ net/              NetworkStateMachine (Wi-Fi/MQTT 논블로킹)
 ├─ control/              Batagota, SafetySupervisor, ModeProfile (MASTER 전용)
 ├─ role/remote_io/       SLAVE 원격 I/O 역할 (명령 적용, 페일세이프) — 향후 삭제/별도 보드 이관 대비 격리
 ├─ config/               ConfigManager (+ CAN/MQTT enable, 발행 주기, TC 주기, 보드레이트, boot mode)
 └─ util/                 Clock (공정/안전/통신 시계), Log (단일 출구)
```

- `Log`: 현재 자유 형식 `Serial` 출력(`batagota.cpp`만 206곳 [코드])을 단일 출구로 모아 모드별로 억제하거나 `log` 메시지로 프레임화한다. **Serial 프로토콜 신뢰성의 전제 조건.**

### 15.2 `.ino` 분리 맵 (현재 줄 번호 기준 [코드])

| 현재 위치 | 내용 | 이동 대상 |
|---|---|---|
| 1–282 | 전역 변수, CAN 구조체, 빌드 타임스탬프 | 각 모듈로 분산 (`CanState` 등 구조체화) |
| 283–673, 3329–3839 | CAN 패킷·MASTER/SLAVE·인터럽트 | `comm/can/` |
| 310–395 | CAN/MQTT enable 플래그 저장 | `config/` |
| 673–1087 | 내부 ADC/DAC/GPIO/PWM, 써미스터 | `drivers/InternalIO` (써미스터 공식은 `control/`) |
| 1087–1241 | 부저, LED | `drivers/Indicator` |
| 1241–1353 | 출력 덤프, 모드별 온도 한계 적용 | `util/` 진단, `control/` |
| 1353–1457 | IO 보드 상태 파싱 | `comm/legacy/` |
| 1457–1700 | 열전대, MUX | `drivers/Thermocouple` |
| 1700–1843 | FET/릴레이/LED → TCA9534 | `io/HwIO` |
| 1864–2474 | UART 수신·명령 처리 | `comm/legacy/UartTextCommand` + 파서 분리 |
| 2474–2557 | 장치 정보, I2C 스캔 | `util/` 진단 |
| 2558–2995 | `setup()`, `loop()` | `main.cpp` + `boot/` |
| 2995–3329 | MQTT 명령 처리 | `comm/legacy/MqttCmdTopic` |

---

## 16. 단계별 진행 계획

각 단계 종료 시 **실보드 회귀 확인**(기존 동작 동일) 후 커밋.

| 단계 | 내용 | 실보드 영향 |
|---|---|---|
| P0 | 현재 미커밋 변경(점화 로직) 커밋 — 기준점 | 없음 |
| P1 | **안전 우선**: SAFE_OUTPUT(부팅 최초 TCA9534 Config=0xFF, DAC 안전값 이동), `safeRestart()`. (H/W pull-down: 사용자) | 안전성 향상 |
| P2 | `.ino` 기계적 분리 (로직 변경 없음) | 없음 |
| P3 | I/O 일원화(HwIO), `Log`, `Clock` 도입 | 없음 (재배치) |
| P4 | JSON 프로토콜 + SerialLink(921600, 스트림 요청 방식) + MQTT `req/rsp/in/out/sys/evt` + NVS 주기. 기존 Status·`ba+` 유지 | 기능 추가 |
| P5 | 부팅 재구성: AP 제거, Serial 프로비저닝, 논블로킹 네트워크 | 부팅 흐름 변경 |
| P6 | BootMode + SimIO + 링크 잠금 + VirtualCan + SIM 보드 ID | SIM 전용 |
| P7 | CAN 개정: 신규 ID 맵(§12.2.1, K4·K5·K6 해결), 명령 프로토콜(§12.3), SLAVE 원격 I/O 역할 분리 | 전 보드 동시 업데이트 필요 |
| P8 | 시간 모델: lockstep, 공정 시간 가속 | SIM 중심 |
| P9 | 모니터 프로그램 (P4 이후 병행 개발 가능) | 없음 |

---

## 17. 미결 사항 / 확인 필요

| # | 항목 | 담당 |
|---|---|---|
| ~~Q1~~ | ~~UART HMI 보드레이트~~ → 921600 확정 (D12) | 완료 |
| ~~Q2~~ | ~~TC 이동평균~~ → 기본 5탭, 명령 변경 (D19) | 완료 |
| ~~Q3~~ | ~~SLAVE 로컬 제어~~ → 없음, CAN 전용 원격 I/O (D20) | 완료 |
| ~~Q4~~ | ~~CAN ID 맵 개정~~ → 채택 (D21, §12.2.1) | 완료 |
| Q5 | TCA9534 입력 상태 내부 풀업 유무 → 10kΩ pull-down 시 핀 전압에서 드라이버 OFF 확인 (§5.4) | 사용자(회로) |
| Q6 | K5(`0x109` 미수신) 실보드 동작 확인 | 구현 시 |
| Q7 | MQTT 발행·Serial 송신 소요 시간, lockstep 달성 배속 측정 | 구현 시 |
| Q8 | `SET_INT_DAC` 값 범위 (`ioBoard.dac` 정의) | 구현 시 |
| Q9 | 각 타이머의 공정/안전 분류 목록 | 구현 시 |
| Q10 | MAX31856 채널 전환 후 변환 완료 시간 | 구현 시 |
