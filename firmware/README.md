# Firmware hardware

Firmware ini memakai protokol teks yang sama dengan `app/protocol.py`.
Library bersama ada di `firmware/libraries/RailwayProtocol`.

## Peta pin

Semua nilai berikut mencerminkan `settings.json`. Pin yang belum ada di diagram
ditandai sebagai asumsi di file itu.

### ESP32 JPL

| Fungsi | Pin | Sumber |
|---|---|---|
| PC | USB UART0 | diagram |
| STATUS OPEN | IO34 | diagram |
| STATUS CLOSE | IO35 | diagram |
| LAMPU SIREN JPL | IO12 | diagram |
| TOMBOL EMERGENCY | IO36 | diagram |
| LoRa UART1 RX | IO16 | asumsi `pins.esp32.uart1_lora.rx` |
| LoRa UART1 TX | IO17 | asumsi `pins.esp32.uart1_lora.tx` |
| MP3 UART2 RX | IO25 | asumsi `pins.esp32.uart2_mp3.rx` |
| MP3 UART2 TX | IO26 | asumsi `pins.esp32.uart2_mp3.tx` |

Level aktif `STATUS OPEN`, `STATUS CLOSE`, dan `TOMBOL EMERGENCY` default
`HIGH`. Nilai itu juga asumsi. Ubah konstanta di sketch bila optocoupler
memakai level aktif `LOW`.

### Arduino Nano lokomotif

| Fungsi | Pin | Sumber |
|---|---|---|
| LoRa RX | D9 | asumsi `pins.arduino_nano.lora_rx` |
| LoRa TX | D10 | asumsi `pins.arduino_nano.lora_tx` |
| Lampu siren | D2 | diagram |
| Buzzer | D3 | diagram |
| Mute | A0 | diagram |
| Target LoRa | `LOKO-01` | asumsi `modules.lora.target_id` |

Mute default aktif `HIGH`. Bila modul memakai aktif `LOW`, ubah
`MUTE_ACTIVE_HIGH` di sketch.

### Arduino Uno JPL

| Fungsi | Pin | Level aktif |
|---|---|---|
| STATUS OPEN | D2 | LOW, `INPUT_PULLUP` |
| STATUS CLOSE | D3 | LOW, `INPUT_PULLUP` |
| TOMBOL EMERGENCY | D6 | LOW, `INPUT_PULLUP` |
| BUZZER | D7 | HIGH |

Sketch `uno_jpl` memakai USB serial `115200`, mengirim `STATE` tiap `500 ms`,
membalas `PING` dengan `PONG`, dan mengontrol D7 lewat `CMD SET_ALARM`.
LoRa dan MP3 tidak dipakai, jadi nonaktifkan keduanya di `settings.json`.

## Peringatan tegangan

Sinyal palang bisa berupa `12/24 V`. Sinyal itu **wajib** lewat optocoupler
atau pembagi tegangan sebelum masuk ESP32. Tidak ada sinyal palang yang
disambungkan langsung ke pin ESP32. Ground dan isolasi harus mengikuti skema
yang disetujui sebelum uji dengan palang asli.

## Protokol

Frame:

```
TYPE|k=v;...*CS
```

`CS` adalah CRC16-CCITT-FALSE 4 digit hex dari teks sebelum `*`. Parameter:
poly `0x1021`, init `0xFFFF`, tanpa refleksi, xorout `0x0000`.

Tipe: `STATE`, `HEART`, `MODULE`, `ACK`, `CMD`, `PING`, `PONG`.

Aturan firmware:

- ESP32 membalas `PING` dengan `PONG` dan membawa `seq` sama.
- ESP32 membalas setiap `CMD` dengan `ACK` berisi `cmd`, `status`, `seq`.
- `CMD|cmd=SET_ALARM;value=1|0;seq=...` mengontrol IO12.
- `CMD|cmd=LORA_ALERT|LORA_CLEAR;value=<target>;seq=...` diteruskan ke UART1.
- `CMD|cmd=MP3_PLAY|MP3_STOP;value=<track>;seq=...` diteruskan ke UART2.
- Nano membalas `LORA_ALERT`/`LORA_CLEAR` dengan `ACK` bila `value` sama
  dengan `TARGET_ID` atau `ALL`.
- ESP32 mengirim `STATE` tiap `hardware.state_interval_ms` dari settings.
- Nano mengirim `HEART` tiap 2 detik dan `MODULE` saat boot.

Perintah MP3 ke UART2 berupa teks `MP3_PLAY <track>` dan `MP3_STOP`.
Ini asumsi karena modul MP3 belum ditentukan. Sesuaikan dengan datasheet modul,
misalnya DFPlayer memakai frame biner 6 byte.

## Kompilasi

```bash
arduino-cli compile \
  --fqbn esp32:esp32:esp32 \
  --libraries firmware/libraries \
  firmware/esp32_jpl

arduino-cli compile \
  --fqbn arduino:avr:nano:cpu=atmega328 \
  --libraries firmware/libraries \
  firmware/nano_loko

arduino-cli compile \
  --fqbn arduino:avr:uno \
  --libraries firmware/libraries \
  firmware/uno_jpl
```

Upload:

```bash
arduino-cli upload -p /dev/ttyUSB0 --fqbn esp32:esp32:esp32 firmware/esp32_jpl
arduino-cli upload -p /dev/ttyACM0 --fqbn arduino:avr:nano:cpu=atmega328 firmware/nano_loko
arduino-cli upload -p /dev/ttyUSB0 --fqbn arduino:avr:uno firmware/uno_jpl
```

Ganti port dengan hasil `/api/ports` atau `arduino-cli board list`.

## Uji tanpa hardware

Library protokol diuji di host dengan `g++` pada `tools/protocol_test.cpp`.
Simulator PC ada di `tools/serial_simulator.py`. Keduanya tidak memerlukan
perangkat fisik.

## Sebelum mode nyata

1. Isi `serial.port` lewat halaman System Settings atau `settings.json`.
2. Konfirmasi pin UART1/UART2 dan pin LoRa Nano dengan wiring aktual.
3. Konfirmasi level aktif input palang dan emergency.
4. Uji CRC dan PING/PONG memakai simulator.
5. Uji IO12 dengan lampu/siren sebelum menyambung alarm Existing.
6. Baru ubah `hardware.mode` menjadi `nyata`.
