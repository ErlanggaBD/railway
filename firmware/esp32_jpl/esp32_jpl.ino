/* ESP32 JPL - penggerak palang, siren, LoRa, dan MP3.
 *
 * Semua konstanta di bawah mencerminkan settings.json. Ubah dua tempat bila
 * parameter wiring berubah. Pin UART1/UART2 dan level aktif input masih
 * merupakan asumsi yang ditandai di settings.json.
 */
#include <Arduino.h>
#include <RailwayProtocol.h>

using namespace RailwayProtocol;

/* settings.json: serial.baudrate, heartbeat.interval, hardware.state_interval_ms */
static const uint32_t USB_BAUD = 115200;
static const unsigned long STATE_INTERVAL_MS = 500;

/* settings.json: modules.lora.baudrate, modules.mp3.baudrate */
static const uint32_t LORA_BAUD = 9600;
static const uint32_t MP3_BAUD = 9600;

/* settings.json: pins.esp32 */
static const int PIN_STATUS_OPEN = 34;
static const int PIN_STATUS_CLOSE = 35;
static const int PIN_SIREN_JPL = 12;
static const int PIN_EMERGENCY = 36;
static const int PIN_LORA_RX = 16;
static const int PIN_LORA_TX = 17;
static const int PIN_MP3_RX = 25;
static const int PIN_MP3_TX = 26;

/* settings.json: hardware.status_open_active / status_close_active / emergency_active */
static const bool OPEN_ACTIVE_HIGH = true;
static const bool CLOSE_ACTIVE_HIGH = true;
static const bool EMERGENCY_ACTIVE_HIGH = true;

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

static bool inputAktif(int pin, bool aktifHigh)
{
    return digitalRead(pin) == (aktifHigh ? HIGH : LOW);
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
    bool buka = inputAktif(PIN_STATUS_OPEN, OPEN_ACTIVE_HIGH);
    bool tutup = inputAktif(PIN_STATUS_CLOSE, CLOSE_ACTIVE_HIGH);
    bool emergency = inputAktif(PIN_EMERGENCY, EMERGENCY_ACTIVE_HIGH);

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

static void prosesUsb(String baris)
{
    baris.trim();
    if (baris.length() == 0) {
        return;
    }

    char type[16] = "";
    char fields[200] = "";
    if (!parseFrame(baris.c_str(), type, sizeof(type), fields, sizeof(fields))) {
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
        digitalWrite(PIN_SIREN_JPL, alarmOutput ? HIGH : LOW);
        kirimAck(cmd, "OK", seq);
        return;
    }

    if (strncmp(cmd, "LORA_", 5) == 0) {
        /* Modul LoRa transparan: teruskan frame protokol yang sudah valid. */
        Serial1.println(baris);
        kirimAck(cmd, "OK", seq);
        return;
    }

    if (strcmp(cmd, "MP3_PLAY") == 0 || strcmp(cmd, "MP3_STOP") == 0) {
        /* Asumsi: UART2 menerima perintah teks "MP3_PLAY <track>" / "MP3_STOP".
         * Sesuaikan dengan datasheet modul MP3 yang dipakai. */
        fieldValue(fields, "value", value, sizeof(value));
        Serial2.print(cmd);
        if (*value) {
            Serial2.print(' ');
            Serial2.print(value);
        }
        Serial2.println();
        kirimAck(cmd, "OK", seq);
        return;
    }

    kirimAck(cmd, "ERR", seq);
}

static void prosesLoRa(String baris)
{
    baris.trim();
    if (baris.length() == 0) {
        return;
    }
    char type[16] = "";
    char fields[200] = "";
    if (parseFrame(baris.c_str(), type, sizeof(type), fields, sizeof(fields))) {
        /* STATE/MODULE/ACK/HEART dari Nano diteruskan apa adanya ke PC. */
        Serial.println(baris);
    }
}

void setup()
{
    Serial.begin(USB_BAUD);
    Serial1.begin(LORA_BAUD, SERIAL_8N1, PIN_LORA_RX, PIN_LORA_TX);
    Serial2.begin(MP3_BAUD, SERIAL_8N1, PIN_MP3_RX, PIN_MP3_TX);

    pinMode(PIN_STATUS_OPEN, INPUT);
    pinMode(PIN_STATUS_CLOSE, INPUT);
    pinMode(PIN_EMERGENCY, INPUT);
    pinMode(PIN_SIREN_JPL, OUTPUT);
    digitalWrite(PIN_SIREN_JPL, LOW);

    delay(50);
    kirimModule("alarm", "READY");
    kirimModule("lora", "READY");
    kirimModule("mp3", "READY");
}

void loop()
{
    while (Serial.available() > 0) {
        prosesUsb(Serial.readStringUntil('\n'));
    }
    while (Serial1.available() > 0) {
        prosesLoRa(Serial1.readStringUntil('\n'));
    }
    if (millis() - lastState >= STATE_INTERVAL_MS) {
        lastState = millis();
        kirimState();
    }
}
