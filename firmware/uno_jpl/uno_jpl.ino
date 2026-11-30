/* Arduino Uno JPL - status palang, tombol emergency, dan buzzer alarm.
 *
 * Pin dan level aktif mengikuti wiring uji:
 * D2 = STATUS_OPEN, D3 = STATUS_CLOSE, D6 = EMERGENCY, D7 = BUZZER.
 * Input memakai INPUT_PULLUP, jadi aktif saat disambung ke GND.
 */
#include <Arduino.h>
#include <RailwayProtocol.h>

using namespace RailwayProtocol;

/* settings.json: serial.baudrate, heartbeat.interval, hardware.state_interval_ms */
static const uint32_t USB_BAUD = 115200;
static const unsigned long STATE_INTERVAL_MS = 500;

/* settings.json: pins.arduino_uno */
static const int PIN_STATUS_OPEN = 2;
static const int PIN_STATUS_CLOSE = 3;
static const int PIN_EMERGENCY = 6;
static const int PIN_BUZZER = 7;

/* settings.json: hardware.status_open_active / status_close_active / emergency_active */
static const bool INPUT_ACTIVE_LOW = true;

/* Buzzer modul aktif HIGH. Ubah ke false bila modul aktif LOW. */
static const bool BUZZER_ACTIVE_HIGH = true;

static unsigned long lastState = 0;
static unsigned long seqCounter = 0;
static bool alarmOutput = false;

static void kirimFrame(const char *type, const char *fields)
{
    char frame[MAX_FRAME];
    size_t panjang = formatFrame(frame, sizeof(frame), type, fields);
    if (panjang == 0) {
        return;
    }
    Serial.println(frame);
}

static void kirimAck(const char *cmd, const char *status, const char *seq)
{
    char fields[160] = "";
    appendField(fields, sizeof(fields), "cmd", cmd);
    appendField(fields, sizeof(fields), "status", status);
    appendField(fields, sizeof(fields), "seq", seq && *seq ? seq : "0");
    kirimFrame("ACK", fields);
}

static void kirimModule(const char *module, const char *status)
{
    char fields[160] = "";
    appendField(fields, sizeof(fields), "module", module);
    appendField(fields, sizeof(fields), "status", status);
    kirimFrame("MODULE", fields);
}

static bool inputAktif(int pin)
{
    int level = digitalRead(pin);
    return INPUT_ACTIVE_LOW ? level == LOW : level == HIGH;
}

static void terapkanBuzzer()
{
    int level = BUZZER_ACTIVE_HIGH ? (alarmOutput ? HIGH : LOW)
                                   : (alarmOutput ? LOW : HIGH);
    digitalWrite(PIN_BUZZER, level);
}

static unsigned long nextSeq()
{
    ++seqCounter;
    if (seqCounter > 999999) {
        seqCounter = 1;
    }
    return seqCounter;
}

static void kirimState()
{
    bool tutup = inputAktif(PIN_STATUS_CLOSE);
    /* CLOSE menang bila OPEN dan CLOSE aktif bersamaan. */
    bool buka = inputAktif(PIN_STATUS_OPEN) && !tutup;
    bool emergency = inputAktif(PIN_EMERGENCY);

    char fields[192] = "";
    char value[32];
    appendField(fields, sizeof(fields), "palang", tutup ? "1" : "0");
    appendField(fields, sizeof(fields), "alarm", alarmOutput ? "1" : "0");
    appendField(fields, sizeof(fields), "emergency", emergency ? "1" : "0");
    appendField(fields, sizeof(fields), "open", buka ? "1" : "0");
    snprintf(value, sizeof(value), "%lu", nextSeq());
    appendField(fields, sizeof(fields), "seq", value);
    kirimFrame("STATE", fields);
}

static void prosesBaris(const char *baris)
{
    char type[16] = "";
    char fields[200] = "";
    if (!parseFrame(baris, type, sizeof(type), fields, sizeof(fields))) {
        return;
    }

    if (strcmp(type, "PING") == 0) {
        char seq[32] = "";
        if (!fieldValue(fields, "seq", seq, sizeof(seq))) {
            snprintf(seq, sizeof(seq), "%lu", nextSeq());
        }
        char balasan[96] = "";
        appendField(balasan, sizeof(balasan), "seq", seq);
        kirimFrame("PONG", balasan);
        return;
    }

    if (strcmp(type, "CMD") != 0) {
        return;
    }

    char cmd[40] = "";
    char value[80] = "";
    char seq[32] = "";
    fieldValue(fields, "cmd", cmd, sizeof(cmd));
    fieldValue(fields, "seq", seq, sizeof(seq));
    if (!*seq) {
        snprintf(seq, sizeof(seq), "%lu", nextSeq());
    }

    if (strcmp(cmd, "SET_ALARM") == 0) {
        fieldValue(fields, "value", value, sizeof(value));
        alarmOutput = strcmp(value, "1") == 0 || strcmp(value, "ON") == 0 ||
                      strcmp(value, "true") == 0;
        terapkanBuzzer();
        kirimAck(cmd, "OK", seq);
        return;
    }

    kirimAck(cmd, "ERR", seq);
}

void setup()
{
    Serial.begin(USB_BAUD);

    pinMode(PIN_STATUS_OPEN, INPUT_PULLUP);
    pinMode(PIN_STATUS_CLOSE, INPUT_PULLUP);
    pinMode(PIN_EMERGENCY, INPUT_PULLUP);
    pinMode(PIN_BUZZER, OUTPUT);
    digitalWrite(PIN_BUZZER, LOW);

    delay(50);
    kirimModule("alarm", "READY");
}

void loop()
{
    static char baris[MAX_FRAME];
    static size_t panjang = 0;

    while (Serial.available() > 0) {
        char c = (char)Serial.read();
        if (c == '\n' || c == '\r') {
            baris[panjang] = '\0';
            if (panjang > 0) {
                prosesBaris(baris);
            }
            panjang = 0;
        } else if (panjang + 1 < sizeof(baris)) {
            baris[panjang++] = c;
        } else {
            panjang = 0;
        }
    }

    if (millis() - lastState >= STATE_INTERVAL_MS) {
        lastState = millis();
        kirimState();
    }
}
