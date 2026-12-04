# Controller-HMI Interface Protocol (UART + MQTT)

## 1. 목적과 범위
이 문서는 외부 HMI가 Controller(ESP32 firmware)와 일치된 방식으로 연동되도록,
현재 프로그램 구현 기준의 UART/MQTT 명령 프로토콜을 통합 정리한 문서입니다.

기준 코드:
- src/BOPDrv_V2p0_ESP32devkitC_ver.ino
  - handleUartReceive
  - handleCmdTopic
  - applyRecipeJsonByStage
- src/batagota.cpp
  - handleUartCommandLine
  - executeRunCommand
- src/MQTTService.cpp
  - MQTT subscribe/publish 동작

---

## 2. 핵심 정책 요약
- UART 입력은 반드시 ba+ 헤더로 시작해야 함
- UART 명령 구분자: CR 또는 LF 둘 다 허용
- UART에서 commandType(set/get/mqtt/can/recipe/기타)은 소문자 기준 처리
- MQTT 명령 payload는 JSON만 허용
- 레시피 데이터 갱신은 UART(ba+recipe)와 MQTT({"recipe":...}) 모두 동일한 필드 규칙 사용
- 레시피 조회 요청(run=1,recipe_no,0)은 현재 구현상 "응답 JSON 1회 출력"이 UART Serial로 발생함

---

## 3. UART 프로토콜

### 3.1 공통 프레임
기본 형식:
ba+<command>=<arg1>,<arg2>,<arg3>

예:
- ba+set=5,1,1
- ba+get=0,0,0
- ba+mqtt=1,1,0
- ba+can=0,1,0
- ba+run=4,2,30
- ba+recipe={...json...}

처리 정책:
1. 입력 문자열 trim
2. 소문자 기준으로 ba+ 헤더 검사
3. 헤더 불일치면 즉시 폐기
4. commandType, argPart 분리
5. 숫자형은 sscanf("%d,%d,%d") 파싱

주의:
- set는 parsed==3일 때만 동작
- get/mqtt/can은 최소 인자 개수만 충족하면 동작
- recipe는 JSON 파싱 실패/검증 실패 시 조용히 무시(별도 에러 문자열 없음)

### 3.2 ba+set=arg1,arg2,arg3
지원 arg1 목록:
- 1: DEBUG_JSON on/off
- 5: MQTT 로그 enable/disable + persist
- 6: CAN 통신 enable/disable + persist
- 7: RELAY 출력 제어
- 8: GPO 출력 제어
- 9: FET 출력 제어
- 10: 내부 DAC 제어
- 11: 외부 DAC target 제어
- 15: STATE_UART_LOG on/off
- 16: HW_SEL_IO_OUT 제어
- 20: ACTIVE_RECIPE 선택
- 21~52: RECIPE_FIELD 직접 설정

세부 규칙:
- arg1=1: ba+set=1,<0|1>,<reserved>
- arg1=5: ba+set=5,<0|1>,<persist>
- arg1=6: ba+set=6,<0|1>,<persist>
- arg1=7: ba+set=7,<ch 0~7>,<0|1>
- arg1=8: ba+set=8,<ch 0~1>,<0|1>
- arg1=9: ba+set=9,<ch 0~7>,<0|1>
- arg1=10: ba+set=10,<ch 0~1>,<level 0~4095>
- arg1=11: ba+set=11,<ch 0~7>,<target>
  - target는 내부적으로 0~500으로 clamp (0.00V~5.00V, 0.01V step)
- arg1=15: ba+set=15,<0|1>,<reserved>
- arg1=16:
  - 핀 제어: ba+set=16,<pin 0~3>,<0|1>
  - 비트필드 제어: ba+set=16,15,<0~15>
- arg1=20: ba+set=20,<recipe_index>,<reserved>
- arg1=21~52: ba+set=<field_id>,<recipe_index>,<value>

### 3.3 ba+get=arg1,arg2,arg3
지원 arg1 목록:
- 0: DEBUG_JSON/STATE_UART_LOG/MQTT/CAN 상태 일괄 출력
- 1: DEBUG_JSON 상태
- 2: HW Board ID
- 5: MQTT 상태
- 6: CAN 상태
- 7: RELAY 상태
- 8: GPO/GPI 상태
- 9: FET 상태
- 10: INT_DAC/EXT_DAC 상태
- 12: ADC 8ch
- 13: TEMP 6ch
- 14: TC 4ch
- 15: STATE_UART_LOG 상태
- 16: HW_SEL_IO 상태
- 20: RECIPE 조회
  - arg2가 유효 recipe index면 해당 레시피 조회
  - 아니면 active recipe 조회

### 3.4 ba+mqtt=arg1,arg2,arg3
- arg1: 1(enable), 0(disable)
- arg2: persist(0/1)
- arg3: reserved

예:
- ba+mqtt=1,1,0
- ba+mqtt=0,1,0

### 3.5 ba+can=arg1,arg2,arg3
- arg1: 1(enable), 0(disable)
- arg2: persist(0/1)
- arg3: reserved

예:
- ba+can=1,1,0
- ba+can=0,1,0

### 3.6 ba+recipe={json}
형식:
ba+recipe={"recipe_no":<n>,"stage_no":<s>, ...}

필수 키:
- recipe_no: 0 <= recipe_no < getRecipeCount()
- stage_no: 0~3

payload 스타일:
1. flat 스타일
- stage 필드를 루트에 직접 기입
2. data 스타일
- stage 필드를 data 객체에 기입

예:
ba+recipe={"recipe_no":1,"stage_no":0,"data":{"smoke_enable":1,"ignite_t1":120,"ignite_t2":140}}

stage_no별 필드:
- stage 0 (ignition)
  - fuel_type
  - smoke_enable
  - ignite_t1
  - ignite_t2
  - pump_condition
  - pump_power
  - reignite_t1
  - reignite_t2
  - pump_on_sec
  - pump_off_sec
- stage 1 (cooking)
  - cook_minutes
  - oven_min
  - oven_max
  - oven_error_pct
  - heater_on_sec
  - heater_off_sec
  - fan_on_sec
  - fan_off_sec
  - spray_time_sec
  - spray_power
- stage 2 (drying)
  - dry_minutes
  - oven_min
  - oven_max
  - oven_error_pct
  - heater_on_sec
  - heater_off_sec
- stage 3 (holding)
  - hold_minutes
  - oven_min
  - oven_max
  - oven_error_pct
  - heater_on_sec
  - heater_off_sec

검증:
- ConfigManager::setRecipeField + validateRecipeProfile 기준
- 예: oven_min < oven_max, spray_power <= 100, fuel_type <= 3 등

### 3.7 ba+run=arg1,arg2,arg3 (batagota 위임)
set/get/mqtt/can/recipe 외 ba+ 명령은 batagota.handleUartCommandLine로 전달됩니다.
대표적으로 run 명령이 여기에 해당합니다.

run target:
- 0: START_INIT
- 1: FIRE_IGNITION (legacy)
- 2: IDLE_WAIT
- 3: HEAT_RAMP_UP
- 4: COOK_START
- 5: RAP_START
- 6: DRY_START
- 7: RESET_START
- 8: OIL_PREHEAT

특수 동작(레시피 전송 요청):
- ba+run=1,<recipe_no>,0
- 동작 순서:
  1. active recipe를 recipe_no로 설정
  2. 레시피 전체 JSON 1회 Serial 출력
  3. smoke_enable 값에 따라 자동 상태 전이
     - smoke_enable=1: FIRE_IGNITION
     - smoke_enable=0: HEAT_RAMP_UP

주의:
- 과거 문서와 달리, 현재 구현은 recipe select 후 상태 전이가 발생함

레시피 JSON 응답 예시:
{"recipe_no":2,"stages":[{"stage_no":0,"fuel_type":0,"smoke_enable":1,"ignite_t1":120,"ignite_t2":140,"pump_condition":1,"pump_power":60,"reignite_t1":90,"reignite_t2":110,"pump_on_sec":6,"pump_off_sec":12},{"stage_no":1,"cook_minutes":480,"oven_min":105,"oven_max":125,"oven_error_pct":5,"heater_on_sec":8,"heater_off_sec":18,"fan_on_sec":20,"fan_off_sec":15,"spray_time_sec":5,"spray_power":40},{"stage_no":2,"dry_minutes":120,"oven_min":65,"oven_max":80,"oven_error_pct":5,"heater_on_sec":6,"heater_off_sec":20},{"stage_no":3,"hold_minutes":180,"oven_min":60,"oven_max":70,"oven_error_pct":4,"heater_on_sec":5,"heater_off_sec":24}]}

### 3.8 JSON Lines 프로토콜 (`{`로 시작하는 줄)
- Serial 속도: 921600bps 8N1
- `{`로 시작하는 줄은 `ba+` 명령이 아니라 JSON 프로토콜로 처리한다.
- 형식·필드 정의: [SIMULATION_DESIGN.md §7~§8](SIMULATION_DESIGN.md#7-메시지-프로토콜)
- 현재 구현 범위 (펌웨어 2.1.0, `src/SerialProtocol.cpp`): `hello`, `ping`, `stream`, `manual`, `run.skip`(시험용: 현재 대기 단계를 조건 충족으로 간주하고 다음 단계로), `cfg.rate.get`, `cfg.rate.set`, `cfg.net.get`, `cfg.net.set`, `hw.get`, `hw.attach`, `hw.set`, `sys.reboot` 요청과 주기 발행 `in`/`out`. Serial과 MQTT `Console/In`·`Out`에서 같다
- 펌웨어 버전: `hello.r`의 `fw` = `MAJOR.MINOR.PATCH` (예: `2.1.0`, [src/Version.h](src/Version.h)). MAJOR는 중요(호환이 깨지는) 변경, MINOR는 기능 추가·변경, PATCH는 릴리즈마다 올린다 (`python tools/bump_version.py patch|minor|major`). 모니터는 지원 최소 버전보다 낮으면 업데이트를 안내한다 ([monitor/core/fw_version.py](monitor/core/fw_version.py) `MIN_FW`).
- 부팅 직후 `in`/`out` 스트림은 꺼져 있고, 기존 디버그 JSON은 기존과 같이 켜져 있다. PC가 `stream`으로 켠다.
- 디버그(상세 상태) JSON(1초, `Batagota::printDebugJSON`)에는 `in`/`out`에 없는 정보만 남긴다: `name`, `time`, `rtc_time`, `ig_on`, `ig_off`, `ig_t1`, `ig_t2`, `err_hist_*`, `err_module`, `err_source`, `err_number`, `err_name`, `remain`, `end`.
  센서·출력 값은 `in`/`out` 스트림에서 받는다 (`state`→out.`st`, `ig_st`/`ig_nm`→out.`ig`, `err_code`→out.`err`, `relay`/`fet`/`led`/`gpo`→out.`rl`/`fe`/`ld`/`go`, `int_dac`/`ext_dac`→out.`di`/`dx`, `tc`→in.`tc`, `temp`→in.`it`, `adc`→in.`ea`, `gpi`→in.`gi`). 이 값이 필요한 HMI는 `stream`으로 `in`/`out`을 켜야 한다.
- `manual` (출력 수동 유지): `{"v":1,"t":"manual","id":1,"d":{"hold":true,"lease_s":300}}` → `manual.r` `{hold, active, remain_ms}`.
  유지 중이고 상태가 IDLE_WAIT이면 알고리즘이 출력(릴레이/FET/DAC)을 쓰지 않아 `ba+set`으로 바꾼 값이 그대로 유지된다 (IGNITOR OFF 강제, FAN/스프레이 DAC, 자동 점화·연기·펠릿 제어 모두 중지).
  `lease_s`(5~300, 기본 300 = 5분) 안에 다시 보내지 않으면 끝나고, IDLE_WAIT이면 릴레이·FET를 모두 OFF 한 뒤 알고리즘 제어로 돌아간다 (테스트 후 끄지 않은 출력 보호, 모니터는 3분마다 갱신). IDLE_WAIT를 벗어나도 끝난다. `hold:false`로 바로 끝내며, IDLE_WAIT이면 이때도 릴레이·FET를 모두 OFF 한다 (모니터는 수동 제어 해제·연결 해제 때 보낸다). 저장되지 않는다. 적용 여부는 `out`의 `mh`(1 = 유지 중)와 보드 로그 `[MANUAL] output hold ON/OFF/expired`로 보인다.

예:
- `{"v":1,"t":"stream","id":1,"d":{"in":true,"out":true}}`
- `{"v":1,"t":"cfg.rate.set","id":2,"d":{"in_ms":200,"out_ms":500,"save":true}}` (in 100ms 이상, out 200ms 이상, 최대 60000ms)

#### WiFi/MQTT 설정 (`cfg.net.get` / `cfg.net.set` / `sys.reboot`)
- 대상: `WiFiConfig` (src/ConfigManager.h), EEPROM 저장. WiFi·MQTT 연결은 부팅 시 적용되므로 저장 후 재부팅이 필요하다.
- 키 (괄호: 최대 byte): `ssid`(31), `wifi_pass`(31), `mqtt_server`(63), `mqtt_port`(1~65535), `mqtt_user`(31), `mqtt_pass`(31), `mqtt_client_id`(31), `mqtt_mode`(영문/숫자 1글자), `mqtt_dev_no`(0~999), `sub_topic`/`cmd_topic`/`pub_topic`(63), `mqtt_enabled`(bool, `ba+set=5`와 같은 플래그, 영구 저장)
- 브로커 연결 방식: `mqtt_transport`(`tcp`=mqtt:// · `tls`=mqtts:// · `ws`=ws:// · `wss`=wss://), `mqtt_path`(47, ws/wss 경로, `/`로 시작), `mqtt_version`(`3.1.1` · `3.1`)
  - `tcp` + `3.1.1`은 기존 PubSubClient, 그 외는 ESP-IDF esp-mqtt로 연결한다 (TLS는 내장 공인 CA 번들로 서버 인증서 검증).
  - 사용자/비밀번호가 비어 있으면 인증 없이 접속한다.
- 공장 기본값 (`src/ConfigManager.h` `DEFAULT_MQTT_*`): `wss://mqtt.batagota.com:443/mqtt-ws`, MQTT 3.1.1, 사용자/비밀번호 없음
  - `cfg.net.get` 응답의 `mqtt_defaults` 객체로 전달되며, `cfg.net.set`에 `mqtt_defaults:true`를 보내면 이 값으로 저장한다.
  - 브로커가 설정되지 않은 보드는 부팅 시 이 값으로 채운다. 이미 브로커가 저장된 보드(이전 펌웨어)는 `tcp`로 유지한다.
- `cfg.net.set`: 위 키 중 바꿀 것만 보낸다. 모든 값을 먼저 검증한 뒤 한 번에 저장하며, 하나라도 틀리면 아무것도 바꾸지 않고 `ok:false`, `err`(`BAD_ARG`/`TOO_LONG`), `field`를 돌려준다.
  - `auto_topics:true`: AP 포털과 같이 `BAGO/<mode><dev_no>/Log|Cmd|Status`로 토픽을 만든다.
  - `reboot:true`: 응답을 보낸 뒤 재부팅한다.
- 응답 `d`에는 위 키 전체와 `wifi_connected`, `ip`, `rssi`, `mqtt_connected`가 들어 있다 (비밀번호 포함, 평문).
- Status 발행 토픽 주의: [§4.1](#41-토픽-구조) 참고 (실제 발행은 `BAGO/<mode><no>/Status` 고정).

예:
- `{"v":1,"t":"cfg.net.get","id":3}`
- `{"v":1,"t":"cfg.net.set","id":4,"d":{"ssid":"plant-wifi","wifi_pass":"****","mqtt_dev_no":15,"auto_topics":true,"reboot":true}}`
- `{"v":1,"t":"sys.reboot","id":5}`

#### I/O 보드 감지 (`hw.get` / `hw.attach` / `hw.set`) — `src/HwMode.h`
빌드 옵션(구 `MCU_ONLY`) 대신 부팅 시 I/O 보드 장치(PCF8574 0x20/0x21/0x22, ADS1015 0x48/0x49, DAC7678 0x4C, MAX31856)를 점검해 모드를 정한다.

| mode | 조건 (setting `auto`) | 동작 |
|---|---|---|
| `real` | 전 장치 응답 | 실제 센서·출력 사용 |
| `nohw` | I2C 장치 0개 (ESP32 단품) | 하드웨어 건너뜀, 보드 ID 0, CAN 꺼짐 |
| `fault` | 일부 장치만 응답 | 있는 장치만 사용, 운전 시작(`run` 0·2·7 외) 차단 |
| `sim` | setting `sim` | I/O 보드가 있어도 사용 안 함 (DAC 안전값만 기록) |

- `hw.get`: `mode`, `setting`, `board_id`, `devices{tca_fet,tca_io,tca_relay,ads_48,ads_49,dac,max31856}` (`hello.r`의 `hw`와 같음)
- `hw.attach`: 다시 점검해 전 장치가 응답하면 `real`로 전환. 실패 `err`: `BUSY`(IDLE 아님), `HW_INCOMPLETE`, `REBOOT_REQUIRED`(보드 ID ≠ 0)
- `hw.set` `{"setting":"auto"|"real"|"sim"}`: NVS 저장, 다음 부팅부터 적용. `real`은 장치가 없으면 `nohw`가 아니라 `fault`
- `hello.r`의 `mcu_only`는 이전 모니터 호환용 (`mode`가 `real`/`fault`가 아니면 true)
- `hello.r`의 `reset`은 마지막 리셋 원인 (`esp_reset_reason`: `POWERON`, `BROWNOUT`, `PANIC`, `TASK_WDT`, `SW` …)
- 보드는 부팅할 때 in/out 스트림 OFF, 상태 JSON ON으로 시작한다. 모니터는 메시지의 `ts`(보드 millis)가 줄어들면 재부팅으로 보고 `hello` → `stream`을 다시 보낸다

### 3.9 Console 링크 (Serial ↔ MQTT 자동 전환)
보드 출력(로그, `ba+` 응답, JSON Lines 응답·`in`/`out` 스트림, 상세 상태 JSON)은 한 번에 한 경로로만 나간다 (`src/Console.h`).

| 토픽 | 방향 | 내용 |
|---|---|---|
| `BAGO/<mode><no>/Console/In` | PC → 보드 | 명령 한 줄 = 메시지 하나 (`ba+...` 또는 `{"v":1,...}`). Serial 입력과 같은 처리기로 처리한다. |
| `BAGO/<mode><no>/Console/Out` | 보드 → PC | 출력 한 줄 = 메시지 하나 (Serial로 나가던 내용 그대로) |

출력 경로 전환 (전환할 때마다 Serial에 `{"v":1,"t":"console","d":{"mode":"mqtt"|"serial","reason":...,"base":"BAGO/M2"}}` 출력):
- 보드 MQTT 연결 → `mqtt` (Serial 출력 중단) / MQTT 끊김 → `serial`
- Serial로 명령 수신 → `serial` / `Console/In`으로 명령 수신 → `mqtt`
- 명령은 두 경로 모두에서 항상 받는다. `hello.r`의 `console` 객체에 현재 `mode`, `mqtt_connected`, `base`가 들어 있다.

모니터 동작 (`monitor/ui/main_window.py`, 툴바 "MQTT 자동 전환"):
1. Serial로 연결 → `hello.r`/`cfg.net.get.r`로 보드 MQTT 연결을 확인하면 보드와 같은 브로커에 접속해 `Console/In`으로 `hello` 전송
2. `Console/Out` 응답을 받으면 Serial 포트를 닫고 모든 명령을 MQTT로 보낸다 (3초마다 `ping`)
3. 8초 동안 수신이 없거나 브로커 연결이 끊기면 Serial 포트를 다시 열고 `hello` 전송 → 보드 출력이 Serial로 돌아온다 (실패 시 30초 후 다시 MQTT 시도)

---

## 4. MQTT 프로토콜

### 4.1 토픽 구조
Subscribe:
- Log topic: config.mqttSubTopic
- Cmd topic: config.mqttCMDTopic

Publish:
- Status topic은 실제 publish 시 다음 포맷으로 강제 생성됨
  - BAGO/<mqttlogMode><mqttlogNumber>/Status
- 즉, publish는 config.mqttPubTopic 문자열을 그대로 사용하지 않음

### 4.2 Cmd topic JSON 명령 우선순위
handleCmdTopic에서 우선 처리되는 JSON 키:
1. set
2. run
3. recipe
4. 그 외 legacy 키(CAN_ENABLE, MQTT_LOG_ENABLE, FET, DAC7678, GPO, PWM, OP_MODE, TEMP_LIMIT_MODE, PELLET_FEED_SEC ...)

### 4.3 MQTT set 명령
형식:
{"set":[cmd,ch,val]}

현재 우선처리 지원 cmd:
- 7: RELAY ch(0~7), val(0|1)
- 8: GPO ch(0~1), val(0|1)
- 9: FET ch(0~7), val(0|1)
- 10: INT_DAC ch(0~1), val(0~4095)
- 11: EXT_DAC ch(0~7), val clamp 0~500
- 20: ACTIVE_RECIPE ch=recipe index

예:
- {"set":[7,3,1]}
- {"set":[11,2,375]}
- {"set":[20,1,0]}

### 4.4 MQTT run 명령
형식:
{"run":[cmd,arg1,arg2]}

동작:
- 내부에서 UART 라인 ba+run=cmd,arg1,arg2 를 구성해 batagota 파서로 전달

예:
- {"run":[4,2,30]}
- {"run":[1,2,0]}

### 4.5 MQTT recipe 명령
형식:
{"recipe":{"recipe_no":n,"stage_no":s,...}}
또는
{"recipe":{"recipe_no":n,"stage_no":s,"data":{...}}}

규칙/검증/stage 필드는 UART ba+recipe와 동일

성공 로그:
- [MQTT CMD] RECIPE_JSON applied: recipe=<n> stage=<s>

실패 로그 예:
- Invalid recipe_no
- Invalid stage_no
- Failed to apply recipe JSON (validation failed)

### 4.6 MQTT에서 레시피 자료 전송 요청 프로토콜
요청:
{"run":[1,<recipe_no>,0]}

현재 구현 응답 채널:
- 레시피 JSON 본문은 UART Serial로 1회 출력됨
- MQTT Cmd topic으로는 별도 ACK JSON을 publish하지 않음

따라서 MQTT-only HMI가 "레시피 전체 JSON 응답"을 반드시 MQTT로 받아야 하는 경우,
현행 firmware에는 전용 MQTT response 프로토콜이 구현되어 있지 않습니다.

---

## 5. UART/MQTT 공통 레시피 필드 ID 맵
(ba+set의 arg1=21~52와 1:1 대응)

- 21 fuel_type
- 22 smoke_enable
- 23 ignite_t1
- 24 ignite_t2
- 25 pump_condition
- 26 pump_power
- 27 reignite_t1
- 28 reignite_t2
- 29 pump_on_sec
- 30 pump_off_sec
- 31 cook_minutes
- 32 cook oven_min
- 33 cook oven_max
- 34 cook oven_error_pct
- 35 cook heater_on_sec
- 36 cook heater_off_sec
- 37 cook fan_on_sec
- 38 cook fan_off_sec
- 39 cook spray_time_sec
- 40 cook spray_power
- 41 dry_minutes
- 42 dry oven_min
- 43 dry oven_max
- 44 dry oven_error_pct
- 45 dry heater_on_sec
- 46 dry heater_off_sec
- 47 hold_minutes
- 48 hold oven_min
- 49 hold oven_max
- 50 hold oven_error_pct
- 51 hold heater_on_sec
- 52 hold heater_off_sec

---

## 6. HMI 연동 권장 시나리오
- UART 기반 HMI
  - 제어: ba+set / ba+run / ba+recipe
  - 조회: ba+get
  - 레시피 요청: ba+run=1,recipe_no,0
- MQTT 기반 HMI
  - 제어: {"set":[...]} / {"run":[...]} / {"recipe":{...}}
  - 상태 수신: BAGO/<mode><number>/Status
  - 레시피 요청: {"run":[1,recipe_no,0]} 가능
    - 단, 현재 레시피 전체 응답 JSON은 UART Serial 출력 경로

---

## 7. 변경 이력
- 2026-04-22
  - UART 프로토콜 문서를 실제 코드 구현(handleUartReceive) 기준으로 전면 정정
  - set/get 지원 항목을 1,5,6,7,8,9,10,11,15,16,20,21~52 기준으로 정리
  - recipe JSON(stage 0~3) 규칙을 실제 applyRecipeJsonByStage와 일치화
  - run=1,recipe_no,0의 실제 동작(레시피 JSON 출력 + 자동 상태 전이) 반영
  - MQTT Cmd protocol(set/run/recipe + legacy keys) 통합 추가
  - 레시피 자료 전송 요청 프로토콜(UART/MQTT) 포함
