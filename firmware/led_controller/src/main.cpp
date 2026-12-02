/*
 * 1F 지도 LED 컨트롤러
 *
 * uno(v1)는 생성된 pin_map.h의 전시번호를, demo_a~demo_d(v2)는
 * 호스트가 지정한 우노 디지털 핀 번호(2~19)를 사용한다.
 * 두 버전 모두 115200 baud에서 줄 단위 ASCII 명령을 받는다.
 */

#include <Arduino.h>

#ifndef DEMO_BOARD_ID
#include "pin_map.h"
#endif

namespace {

constexpr uint32_t BLINK_INTERVAL_MS = 500;
constexpr uint8_t STATE_OFF = 0;
constexpr uint8_t STATE_ON = 1;
constexpr uint8_t STATE_BLINK = 2;

}  // namespace

#ifndef DEMO_BOARD_ID

namespace {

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

#else

namespace {

static_assert(DEMO_BOARD_ID >= 'A' && DEMO_BOARD_ID <= 'D', "Invalid demo board ID");
constexpr uint8_t FIRST_PIN = 2;
constexpr uint8_t LAST_PIN = 19;
constexpr uint32_t LEASE_INTERVAL_MS = 15000;
constexpr size_t LINE_BUFFER = sizeof("S 19 2\r") - 1;

uint8_t states[LAST_PIN - FIRST_PIN + 1];
uint32_t configured_pins = 0;
bool blink_phase = false;
uint32_t last_blink_ms = 0;
bool lease_active = false;
uint32_t last_lease_ms = 0;
char line[LINE_BUFFER];
size_t line_length = 0;
bool line_overflow = false;

void printIdentity(const __FlashStringHelper *prefix) {
  Serial.print(prefix);
  Serial.print(F(" led-controller "));
  Serial.print(static_cast<char>(DEMO_BOARD_ID));
  Serial.println(F(" v2"));
}

void clearOutputs() {
  for (uint8_t pin = FIRST_PIN; pin <= LAST_PIN; ++pin) {
    uint8_t &state = states[pin - FIRST_PIN];
    if (state != STATE_OFF) {
      digitalWrite(pin, LOW);
      state = STATE_OFF;
    }
  }
  lease_active = false;
}

void setOutput(uint8_t pin, uint8_t state) {
  const uint8_t index = pin - FIRST_PIN;
  states[index] = state;
  const bool lit = state == STATE_ON || (state == STATE_BLINK && blink_phase);
  digitalWrite(pin, lit ? HIGH : LOW);
  const uint32_t bit = uint32_t{1} << index;
  if ((configured_pins & bit) == 0) {
    pinMode(pin, OUTPUT);
    configured_pins |= bit;
  }
}

void renewLease(uint32_t now) {
  last_lease_ms = now;
  lease_active = true;
}

void printState() {
  Serial.print('Q');
  for (uint8_t pin = FIRST_PIN; pin <= LAST_PIN; ++pin) {
    Serial.print(' ');
    Serial.print(pin);
    Serial.print(':');
    Serial.print(states[pin - FIRST_PIN]);
  }
  Serial.println();
}

void handleCommand(size_t length, uint32_t now) {
  if (length == 1) {
    switch (line[0]) {
      case 'P':
        printIdentity(F("PONG"));
        return;
      case 'C':
        clearOutputs();
        Serial.println(F("OK C"));
        return;
      case 'Q':
        renewLease(now);
        printState();
        return;
    }
  }
  if ((length == 5 || length == 6) && line[0] == 'S' && line[1] == ' ' &&
      line[length - 2] == ' ' && line[length - 1] >= '0' && line[length - 1] <= '2') {
    uint8_t pin = 0;
    if (length == 5 && line[2] >= '2' && line[2] <= '9') {
      pin = line[2] - '0';
    } else if (length == 6 && line[2] == '1' && line[3] >= '0' && line[3] <= '9') {
      pin = 10 + (line[3] - '0');
    }
    if (pin >= FIRST_PIN && pin <= LAST_PIN) {
      const uint8_t state = line[length - 1] - '0';
      setOutput(pin, state);
      renewLease(now);
      Serial.print(F("OK S "));
      Serial.print(pin);
      Serial.print(' ');
      Serial.println(state);
      return;
    }
  }
  if (length != 0) {
    Serial.println(F("ERR invalid command"));
  }
}

void readCommand(uint32_t now) {
  const int incoming = Serial.read();
  if (incoming < 0) {
    return;
  }
  if (incoming == '\n') {
    if (line_overflow) {
      Serial.println(F("ERR line too long"));
    } else {
      // Accept CRLF, but do not treat embedded CR or NUL as a terminator.
      const bool has_cr = line_length > 0 && line[line_length - 1] == '\r';
      handleCommand(line_length - has_cr, now);
    }
    line_overflow = false;
    line_length = 0;
  } else if (line_length < sizeof(line)) {
    line[line_length++] = static_cast<char>(incoming);
  } else {
    line_overflow = true;
  }
}

}  // namespace

void setup() {
  // Leave all LED pins in their reset input mode until individually selected.
  Serial.begin(115200);
  printIdentity(F("READY"));
}

void loop() {
  const uint32_t now = millis();
  if (lease_active && now - last_lease_ms >= LEASE_INTERVAL_MS) {
    clearOutputs();
  }
  if (now - last_blink_ms >= BLINK_INTERVAL_MS) {
    last_blink_ms = now;
    blink_phase = !blink_phase;
    for (uint8_t pin = FIRST_PIN; pin <= LAST_PIN; ++pin) {
      if (states[pin - FIRST_PIN] == STATE_BLINK) {
        digitalWrite(pin, blink_phase ? HIGH : LOW);
      }
    }
  }
  // Handle one byte per iteration so timeouts still run under serial traffic.
  readCommand(now);
}

#endif
