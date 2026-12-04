"""Channel labels and UART command codes for firmware v2.x.

Labels follow the enums in src/batagota.h; command codes follow
UART_COMMAND_PROTOCOL.md (section 3). Keep this file in sync with both.
"""

RELAY_NAMES = ["HEATER_1", "HEATER_2", "IGNITOR", "AIRPUMP",
               "DC_AIR", "LIQ_PUMP", "DC_FAN", "TEST"]
FET_NAMES = ["FAN_AIR", "FAN_SMOKE", "FET3", "FET4", "FET5", "FET6", "FET7", "FET8"]
GPO_NAMES = ["GPO1", "GPO2"]
GPI_NAMES = ["GPI1", "GPI2"]
LED_NAMES = ["LED0", "LED1", "LED2", "BUZZER"]

TEMP_NAMES = ["BBQ1", "BBQ2", "BBQ3", "BBQ4", "SMOKE_TANK", "OUTSIDE"]
TC_NAMES = ["TC_NEAR_IGN", "TC_FAR_IGN", "TC_FRONT_OVEN", "TC_BACK_OVEN"]
ADC_NAMES = [f"EXT_ADC{i}" for i in range(8)]
INT_DAC_NAMES = ["INT_DAC_GPIO25", "INT_DAC_GPIO26"]
EXT_DAC_NAMES = ["EXT_DAC0", "EXT_DAC1_FAN", "EXT_DAC2_SPRAY", "EXT_DAC3",
                 "EXT_DAC4", "EXT_DAC5", "EXT_DAC6", "EXT_DAC7"]

# ba+run=<target>,0,0  (UART_COMMAND_PROTOCOL.md 3.7)
RUN_TARGETS = [
    (0, "START_INIT"),
    (1, "FIRE_IGNITION (legacy)"),
    (2, "IDLE_WAIT"),
    (3, "HEAT_RAMP_UP"),
    (4, "COOK_START"),
    (5, "RAP_START"),
    (6, "DRY_START"),
    (7, "RESET_START"),
    (8, "OIL_PREHEAT"),
]

# ba+set=<code>,<ch>,<value>
SET_DEBUG_JSON = 1
SET_RELAY = 7
SET_GPO = 8
SET_FET = 9


def cmd_set(code: int, a2: int, a3: int) -> str:
    return f"ba+set={code},{a2},{a3}"


def cmd_get(code: int, a2: int = 0, a3: int = 0) -> str:
    return f"ba+get={code},{a2},{a3}"


def cmd_run(target: int, a2: int = 0, a3: int = 0) -> str:
    return f"ba+run={target},{a2},{a3}"


# Batagota::getStateNameStr (src/batagota.cpp). Used when only the numeric state is known.
STATE_NAMES = {
    0: "START_INIT", 1: "START_CHECK_SENSOR", 2: "START_READY", 3: "START_COMPLETE",
    1000: "IDLE_WAIT", 1001: "IDLE_MONITOR", 1002: "IDLE_SHUTDOWN",
    2000: "FIRE_IGNITION", 2001: "FIRE_FIRING", 2002: "FIRE_STABILIZE", 2003: "FIRE_RUNNING", 2004: "FIRE_ALARM",
    3000: "HEAT_RAMP_UP", 3001: "HEAT_STABILIZE", 3002: "HEAT_MAINTAIN", 3003: "HEAT_ALARM",
    4000: "COOK_START", 4001: "COOK_IN_PROGRESS", 4002: "COOK_COMPLETE", 4003: "COOK_HOLD",
    5000: "OIL_PREHEAT", 5001: "OIL_READY", 5002: "OIL_COOKING", 5003: "OIL_COOLING",
    6000: "RAP_START", 6001: "RAP_RUNNING", 6002: "RAP_COMPLETE",
    7000: "DRY_START", 7001: "DRY_RUNNING", 7002: "DRY_COMPLETE",
    8000: "RESET_START", 8001: "RESET_CLEANUP", 8002: "RESET_COMPLETE",
}
ALARM_STATES = {2004, 3003}
