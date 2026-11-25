/*
 * 1F 지도 LED 컨트롤러 (임시 아두이노 펌웨어)
 *
 * 전시 16곳의 LED를 시리얼 명령으로 켜고 끈다. 호스트(랩탑/라즈베리)는
 * docs/led-protocol.md 의 줄 단위 ASCII 명령만 보내면 되고, 핀 배선은
 * data/floor1_leds.csv 에서 생성된 include/pin_map.h 를 따른다.
 *
 * 명령: P(핑) C(전체 소등) S <전시번호> <0|1|2> (2=점멸) Q(상태 조회)
 * 응답: READY ..., PONG ..., OK ..., Q <번호>:<상태> ..., ERR ...
 */

#include <Arduino.h>

#include "pin_map.h"

namespace {

constexpr uint32_t BLINK_INTERVAL_MS = 500;
constexpr uint8_t STATE_OFF = 0;
constexpr uint8_t STATE_ON = 1;
constexpr uint8_t STATE_BLINK = 2;
constexpr size_t LINE_BUFFER = 32;

uint8_t states[EXHIBIT_COUNT];
bool blink_phase = false;
uint32_t last_blink_ms = 0;
char line[LINE_BUFFER];
size_t line_length = 0;

void writeOutputs() {
  for (uint8_t index = 0; index < EXHIBIT_COUNT; ++index) {
    const uint8_t state = states[index];
    const bool lit = state == STATE_ON || (state == STATE_BLINK && blink_phase);
    digitalWrite(EXHIBIT_PINS[index], lit ? HIGH : LOW);
  }
}

int indexOfExhibit(long number) {
  for (uint8_t index = 0; index < EXHIBIT_COUNT; ++index) {
    if (EXHIBIT_NUMBERS[index] == number) {
      return index;
    }
  }
  return -1;
}

void printState() {
  Serial.print(F("Q"));
  for (uint8_t index = 0; index < EXHIBIT_COUNT; ++index) {
    Serial.print(' ');
    Serial.print(EXHIBIT_NUMBERS[index]);
    Serial.print(':');
    Serial.print(states[index]);
  }
  Serial.println();
}

void handleCommand(char *command) {
  switch (command[0]) {
    case 'P':
      Serial.println(F("PONG led-controller 1f v1"));
      return;
    case 'C':
      for (uint8_t index = 0; index < EXHIBIT_COUNT; ++index) {
        states[index] = STATE_OFF;
      }
      writeOutputs();
      Serial.println(F("OK C"));
      return;
    case 'Q':
      printState();
      return;
    case 'S': {
      char *number_text = strtok(command + 1, " ");
      char *state_text = strtok(nullptr, " ");
      if (number_text == nullptr || state_text == nullptr) {
        Serial.println(F("ERR usage S <n> <0|1|2>"));
        return;
      }
      const long number = strtol(number_text, nullptr, 10);
      const long state = strtol(state_text, nullptr, 10);
      const int index = indexOfExhibit(number);
      if (index < 0) {
        Serial.println(F("ERR unknown exhibit"));
        return;
      }
      if (state < STATE_OFF || state > STATE_BLINK) {
        Serial.println(F("ERR state must be 0, 1 or 2"));
        return;
      }
      states[index] = static_cast<uint8_t>(state);
      writeOutputs();
      Serial.print(F("OK S "));
      Serial.print(number);
      Serial.print(' ');
      Serial.println(state);
      return;
    }
    case '\0':
      return;
    default:
      Serial.println(F("ERR unknown command"));
      return;
  }
}

}  // namespace

void setup() {
  for (uint8_t index = 0; index < EXHIBIT_COUNT; ++index) {
    pinMode(EXHIBIT_PINS[index], OUTPUT);
    digitalWrite(EXHIBIT_PINS[index], LOW);
    states[index] = STATE_OFF;
  }
  Serial.begin(115200);
  Serial.println(F("READY led-controller 1f v1"));
}

void loop() {
  while (Serial.available() > 0) {
    const char incoming = static_cast<char>(Serial.read());
    if (incoming == '\n' || incoming == '\r') {
      if (line_length > 0) {
        line[line_length] = '\0';
        line_length = 0;
        handleCommand(line);
      }
      continue;
    }
    if (line_length < LINE_BUFFER - 1) {
      line[line_length++] = incoming;
    }
  }

  const uint32_t now = millis();
  if (now - last_blink_ms >= BLINK_INTERVAL_MS) {
    last_blink_ms = now;
    blink_phase = !blink_phase;
    writeOutputs();
  }
}
