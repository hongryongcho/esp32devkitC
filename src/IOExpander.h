#ifndef IOEXPANDER_H
#define IOEXPANDER_H

#include <Wire.h>

// I/O board expanders 0x20 (FET), 0x21 (IO: P0-P3 board ID in, P4-P7 LED out), 0x22 (Relay) are
// PCF8574 (confirmed 2026-12-04). PCF8574 has no registers: every byte written goes straight to the
// 8 pins, a read returns the 8 pin levels. Pins used as inputs must be written 1 (quasi-bidirectional).
// Never send TCA9534-style register bytes (0x00..0x03): they become output values.
class IOExpander {
public:
    IOExpander(uint8_t address, uint8_t inputMask = 0x00);
    void begin(TwoWire &wire = Wire);
    void write(uint8_t pin, bool level);
    void writePort(uint8_t value);
    uint8_t readAll();                 // pin levels (1-byte read, no write)
    uint8_t getOutputShadow() const;
    bool isAttached() const { return attached; }
private:
    void push();
    uint8_t addr;
    uint8_t inputMask;                 // pins kept at 1 so they can be read as inputs
    uint8_t outputShadow;
    TwoWire* bus = nullptr;
    // begin() not called (no I/O board, HwMode NOHW/SIM, relay-only diagnostics): no bus access,
    // only the shadow is updated.
    bool attached = false;
};

extern IOExpander ioEx_FET;
extern IOExpander ioEx_IO;
extern IOExpander ioEx_Relay;
void TCA9534_Setup(void);
void TCA9534_FET_TestLoop(void);
void Set_TCA9534_LED_ch_Status(uint8_t channel, uint8_t status);
void Set_TCA9534_FET_ch_Status(uint8_t channel, uint8_t status);
void Set_TCA9534_Relay_ch_Status(uint8_t channel, uint8_t status);
uint8_t Get_TCA9534_FET_Status(void);
uint8_t Get_TCA9534_Relay_Status(void);
uint8_t Set_TCA9534_Relay_Status(uint8_t status);
uint8_t Get_IO21_Raw_Port_Status(void);
uint8_t Get_IO21_Output_Port_Status(void);
uint8_t Get_IO21_Config_Status(void);
int Get_Board_ID_Number(void);  // 보드 ID 읽기 함수 추가

#endif // IOEXPANDER_H
