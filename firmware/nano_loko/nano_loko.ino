/* Arduino Nano lokomotif - siren, buzzer, dan mute lewat LoRa.
 *
 * Pin dan target mengikuti settings.json:
 * pins.arduino_nano, modules.lora.target_id.
 * Mute aktif HIGH masih asumsi; sesuaikan bila input bersifat aktif-low.
 */
#include <Arduino.h>
#include <SoftwareSerial.h>
#include <RailwayProtocol.h>

using namespace RailwayProtocol;

/* settings.json: modules.lora.baudrate */
static const uint32_t LORA_BAUD = 9600;

/* settings.json: pins.arduino_nano */
static const int PIN_SIREN = 2;
static const int PIN_BUZZER = 3;
static const int PIN_MUTE = A0;
static const int PIN_LORA_RX = 9;
static const int PIN_LORA_TX = 10;

/* settings.json: modules.lora.target_id */
static const char *TARGET_ID = "LOKO-01";

/* Asumsi: A0 HIGH = mute. Bila modul aktif-low, ubah ke false. */
static const bool MUTE_ACTIVE_HIGH = true;

static const unsigned long HEART_INTERVAL_MS = 2000;
static const unsigned long MUTE_POLL_MS = 200;

SoftwareSerial lora(PIN_LORA_RX, PIN_LORA_TX);

static bool alarmState = false;
static unsigned long seqCounter = 0;
static unsigned long lastHeart = 0;
static unsigned long lastMute = 0;

static void kirimFrame(const char *type, const char *fields)
{
    char frame[MAX_FRAME];
    size_t panjang = formatFrame(frame, sizeof(frame), type, fields);
    if (panjang == 0) {
        return;
    }
    lora.println(frame);
}

static void kirimAck(const char *cmd, const char *status, const char *seq)
{
    char fields[160] = "";
    appendField(fields, sizeof(fields), "cmd", cmd);
    appendField(fields, sizeof(fields), "status", status);
    appendField(fields, sizeof(fields), "seq", seq && *seq ? seq : "0");
    kirimFrame("ACK", fields);
}

static unsigned long nextSeq()
{
    ++seqCounter;
    if (seqCounter > 999999) {
        seqCounter = 1;
    }
    return seqCounter;
}

static bool muteAktif()
{
    int nilai = analogRead(PIN_MUTE);
    return MUTE_ACTIVE_HIGH ? nilai > 512 : nilai < 512;
}

static void terapkanOutput()
{
    digitalWrite(PIN_SIREN, alarmState ? HIGH : LOW);
    digitalWrite(PIN_BUZZER, alarmState && !muteAktif() ? HIGH : LOW);
}

static void prosesFrame(const char *baris)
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
    char value[64] = "";
    char seq[32] = "";
    fieldValue(fields, "cmd", cmd, sizeof(cmd));
    fieldValue(fields, "seq", seq, sizeof(seq));
    if (!*seq) {
        snprintf(seq, sizeof(seq), "%lu", nextSeq());
    }

    if (strcmp(cmd, "LORA_ALERT") != 0 && strcmp(cmd, "LORA_CLEAR") != 0) {
        return;
    }

    fieldValue(fields, "value", value, sizeof(value));
    bool untukKita = strcmp(value, TARGET_ID) == 0 || strcmp(value, "ALL") == 0;
    const char *status = untukKita ? "OK" : "SKIP";
    if (untukKita) {
        alarmState = strcmp(cmd, "LORA_ALERT") == 0;
        terapkanOutput();
    }
    kirimAck(cmd, status, seq);
}

void setup()
{
    pinMode(PIN_SIREN, OUTPUT);
    pinMode(PIN_BUZZER, OUTPUT);
    pinMode(PIN_MUTE, INPUT);
    digitalWrite(PIN_SIREN, LOW);
    digitalWrite(PIN_BUZZER, LOW);

    Serial.begin(9600);
    lora.begin(LORA_BAUD);

    char fields[160] = "";
    appendField(fields, sizeof(fields), "module", "lora");
    appendField(fields, sizeof(fields), "status", "READY");
    appendField(fields, sizeof(fields), "detail", TARGET_ID);
    kirimFrame("MODULE", fields);
}

void loop()
{
    static char baris[MAX_FRAME];
    static size_t panjang = 0;

    while (lora.available() > 0) {
        char c = (char)lora.read();
        if (c == '\n' || c == '\r') {
            baris[panjang] = '\0';
            if (panjang > 0) {
                prosesFrame(baris);
            }
            panjang = 0;
        } else if (panjang + 1 < sizeof(baris)) {
            baris[panjang++] = c;
        } else {
            panjang = 0;
        }
    }

    if (millis() - lastMute >= MUTE_POLL_MS) {
        lastMute = millis();
        if (alarmState) {
            terapkanOutput();
        }
    }

    if (millis() - lastHeart >= HEART_INTERVAL_MS) {
        lastHeart = millis();
        char fields[96] = "";
        char nilai[32];
        snprintf(nilai, sizeof(nilai), "%lu", nextSeq());
        appendField(fields, sizeof(fields), "seq", nilai);
        kirimFrame("HEART", fields);
    }
}
