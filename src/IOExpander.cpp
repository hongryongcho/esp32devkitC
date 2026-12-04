#include "Console.h"
#include "IOExpander.h"
#include "HwMode.h"
#include "IOBoard.h"
#include "main.h"  // rSys 사용을 위한 main.h 추가
#include <Arduino.h>

// LED 출력 상태 추적을 위한 전역 변수
static uint8_t led_output_state = 0x00;  // 핀 4,5,6,7의 출력 상태 추적

IOExpander ioEx_FET(0x20);
// 0x21: P0-P3 board ID inputs (kept at 1), P4-P7 LED outputs
IOExpander ioEx_IO(0x21, 0x0F);
IOExpander ioEx_Relay(0x22);

IOExpander::IOExpander(uint8_t address, uint8_t inMask)
    : addr(address), inputMask(inMask), outputShadow(inMask) {}

void IOExpander::begin(TwoWire &wire) {
    bus = &wire;
    attached = true;
    outputShadow = inputMask;          // all outputs 0 (FET/Relay/LED off), input pins 1
    push();
    Console.printf("PCF8574 0x%02X initialized: port <- 0x%02X\n", addr, outputShadow);
}

void IOExpander::write(uint8_t pin, bool level) {
    if (pin > 7) {
        return;
    }
    if (level) {
        outputShadow |= (1 << pin);
    } else {
        outputShadow &= ~(1 << pin);
    }
    if (!attached) return;
    push();
}

void IOExpander::writePort(uint8_t value) {
    outputShadow = value;
    if (!attached) return;
    push();
}

// One port write: [shadow | input pins], a single byte (PCF8574: no register byte).
void IOExpander::push() {
    const uint8_t v = outputShadow | inputMask;
    bus->beginTransmission(addr);
    bus->write(v);
    const uint8_t rc = bus->endTransmission();
    if (rc != 0) {
        Console.printf("[HW] PCF8574 0x%02X write 0x%02X failed rc=%u\n", addr, v, rc);
    }
}

uint8_t IOExpander::getOutputShadow() const {
    return outputShadow;
}

uint8_t IOExpander::readAll() {
    if (!attached) return 0;
    while (bus->available()) bus->read();
    if (bus->requestFrom(addr, (uint8_t)1) != 1) return 0xFF;
    return (uint8_t)bus->read();
}

void TCA9534_Setup(void)
{
    // Wire.begin(19, 18); // setup in main (SDA=19, SCL=18)
    ioEx_FET.begin(Wire);
    ioEx_IO.begin(Wire);
    ioEx_Relay.begin(Wire);
    ioBoard.loop_cnt=0;
    
    delay(100); // 초기화 후 안정화 시간

    Console.println("=====================================");
}

uint8_t Get_TCA9534_FET_Status(void)
{
    uint8_t status = ioEx_FET.readAll();
    Console.print("IOExpander(0x20) FET status: ");
    Console.println(status, BIN);
    return status;
}
uint8_t Get_TCA9534_Relay_Status(void)
{
    uint8_t status = ioEx_Relay.readAll();
    Console.print("IOExpander(0x22) Relay status: ");
    Console.println(status, BIN);
    return status;
}
uint8_t Get_TCA9534_INPUT_Status(void)
{
    uint8_t status = ioEx_IO.readAll();
    Console.print("IOExpander(0x21) INPUT status: ");
    Console.println(status, BIN);
    return status;
}


// 0x21 pin levels (PCF8574 1-byte read, no write)
uint8_t Get_IO21_Raw_Port_Status(void)
{
    if (!ioEx_IO.isAttached()) return 0xFF;   // no I/O board: 0x21 untouched
    return ioEx_IO.readAll();
}

// 0x21 last written port byte (PCF8574 has no output register to read)
uint8_t Get_IO21_Output_Port_Status(void)
{
    return ioEx_IO.getOutputShadow() | 0x0F;
}

// PCF8574 has no configuration register: P0-P3 used as inputs (kept 1), P4-P7 outputs
uint8_t Get_IO21_Config_Status(void)
{
    return 0x0F;
}


// 보드 ID 읽기 함수 (핀 0,1,2,3에서 4비트 값)
int Get_Board_ID_Number(void)
{
    uint8_t status = Get_IO21_Raw_Port_Status();
    int board_id = status & 0x0F;  // 하위 4비트만 추출 (핀 0,1,2,3)
    return board_id;
}
void Set_TCA9534_FET_ch_Status(uint8_t channel, uint8_t status)
{
    if(channel > 7) {
        Console.println("Invalid channel for Set_TCA9534_FET_ch_Status");
        return ; 
    }
    ioEx_FET.write(channel, status & 0x01);
    return;
}

void Set_TCA9534_Relay_ch_Status(uint8_t channel, uint8_t status)
{
    if(channel > 7) {
        Console.println("Invalid channel for Set_TCA9534_Relay_ch_Status");
        return ; 
    }
    ioEx_Relay.write(channel, status & 0x01);
    return;
}

void Set_TCA9534_LED_ch_Status(uint8_t channel, uint8_t status)
{
    if(channel > 3) {
        Console.println("Invalid channel for Set_TCA9534_LED_ch_Status");
        return;
    }
    
    // LED 상태 업데이트
    if (status & 0x01) {
        led_output_state |= (1 << channel);  // 해당 비트 설정
    } else {
        led_output_state &= ~(1 << channel); // 해당 비트 클리어
    }

    // LED0-3은 P4-P7에 1:1 매핑
    uint8_t output = ioEx_IO.getOutputShadow();
    uint8_t pin = channel + 4;
    if (status & 0x01) {
        output |= (1 << pin);
    } else {
        output &= ~(1 << pin);
    }
    ioEx_IO.writePort(output);

    return;
}

uint8_t Set_TCA9534_Relay_Status(uint8_t status)
{
    ioEx_Relay.writePort(status);
    return ioEx_Relay.getOutputShadow();
}
uint8_t Set_TCA9534_OUTPUT_Status(uint8_t channel, uint8_t status)
{
    if(channel ==4){
        if(status & 0x01) {
            ioEx_IO.write(4, 1); // Set GPO4 high
        } else {
            ioEx_IO.write(4, 0); // Set GPO4 low
        }
    }
    else if(channel ==5){
        if(status & 0x01) {
            ioEx_IO.write(5, 1); // Set GPO5 high
        } else {
            ioEx_IO.write(5, 0); // Set GPO5 low
        }
    }
    else if(channel ==6){
        if(status & 0x01) {
            ioEx_IO.write(6, 1); // Set GPO6 high
        } else {
            ioEx_IO.write(6, 0); // Set GPO6 low
        }
    }
    else if(channel ==7){
        if(status & 0x01) {
            ioEx_IO.write(7, 1); // Set GPO7 high
        } else {
            ioEx_IO.write(7, 0); // Set GPO7 low
        }
    }
    else {
        Console.println("Invalid channel for Set_TCA9534_OUTPUT_Status");
        return 0xFF; // Error code
    }
    return Get_TCA9534_INPUT_Status();
}

void TCA9534_FET_TestLoop(void)
{
    int dir;
    int channel;
    channel = ioBoard.loop_cnt%8;
    ioBoard.loop_cnt++;
    if(ioBoard.loop_cnt<8) dir =0;
    else if(ioBoard.loop_cnt<16) {
        dir=1;
    }
    else ioBoard.loop_cnt=0;
    ioEx_FET.write(channel, dir);
    uint8_t inputs = ioEx_IO.readAll();
    // Console.print("IOExpander(0x21) inputs (0~3): ");
    // Console.println(inputs & 0x0F, BIN);
}
