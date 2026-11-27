"""Buat artifact laporan bukti WA secara otomatis di folder report/.

Menjalankan perintah uji tanpa hardware fisik, menyimpan log nyata, lalu
menulis LAPORAN_WA.md, CHECKLIST_WA.md, dan ringkasan.json.

Jalankan:

    .venv/bin/python tools/generate_wa_report.py
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "report"
BUKTI = REPORT / "bukti"
DEMO = REPORT / "demo"
RINGKASAN = REPORT / "ringkasan.json"

PY = ROOT / ".venv" / "bin" / "python"
if not PY.exists():
    PY = Path(__file__).resolve()

PERINTAH = [
    {
        "kunci": "demo",
        "nama": "Demo live simulator",
        "label": "simulator",
        "file": "00_demo_simulator.txt",
        "perintah": f"{PY} report/demo/jalankan_demo.py --cepat --port 8765",
        "harapan": "DEMO SELESAI",
    },
    {
        "kunci": "screenshot",
        "nama": "Tangkap 7 screenshot UI dari demo live",
        "label": "tampilan UI",
        "file": "07_tangkap_screenshot_ui.txt",
        "perintah": "python3 tools/capture_wa_screenshots.py",
        "harapan": "SCREENSHOT UI SELESAI",
    },
    {
        "kunci": "uji_akhir",
        "nama": "Uji akhir Tahap 1-6",
        "label": "simulator",
        "file": "01_uji_akhir_simulator.txt",
        "perintah": f"{PY} tools/test_end_to_end.py",
        "harapan": "UJI AKHIR LULUS",
    },
    {
        "kunci": "crc",
        "nama": "Uji CRC dan parser firmware di host",
        "label": "kompilasi firmware",
        "file": "02_protokol_crc_host.txt",
        "perintah": (
            "mkdir -p /tmp/opencode && "
            "g++ -std=c++17 -Wall -Wextra tools/protocol_test.cpp "
            "-o /tmp/opencode/protocol_test && /tmp/opencode/protocol_test"
        ),
        "harapan": "PROTOKOL FIRMWARE LULUS",
    },
    {
        "kunci": "esp32",
        "nama": "Kompilasi firmware ESP32",
        "label": "kompilasi firmware",
        "file": "03_kompilasi_esp32.txt",
        "perintah": (
            "arduino-cli compile --fqbn esp32:esp32:esp32 "
            "--libraries firmware/libraries firmware/esp32_jpl"
        ),
        "harapan": None,
    },
    {
        "kunci": "nano",
        "nama": "Kompilasi firmware Arduino Nano",
        "label": "kompilasi firmware",
        "file": "04_kompilasi_nano.txt",
        "perintah": (
            "arduino-cli compile --fqbn arduino:avr:nano:cpu=atmega328 "
            "--libraries firmware/libraries firmware/nano_loko"
        ),
        "harapan": None,
    },
    {
        "kunci": "pin",
        "nama": "Peta pin dan perintah modul dari sumber",
        "label": "kompilasi firmware",
        "file": "05_peta_pin_firmware.txt",
        "perintah": (
            "grep -RInE 'IO34|IO35|IO36|IO12|uart1_lora|uart2_mp3|"
            "LORA_ALERT|MP3_PLAY|MUTE_ACTIVE_HIGH|TARGET_ID' "
            "firmware/esp32_jpl firmware/nano_loko firmware/README.md settings.json"
        ),
        "harapan": "IO34",
    },
    {
        "kunci": "sintaks",
        "nama": "Pemeriksaan sintaks aplikasi dan UI",
        "label": "simulator",
        "file": "06_sintaks_aplikasi_ui.txt",
        "perintah": (
            f"{PY} -m py_compile app/*.py tools/*.py report/demo/*.py && "
            "node --check app/ui/static/app.js"
        ),
        "harapan": None,
    },
]

CAPTION = [
    "Simulator ESP32 PTY menjalankan alur Terhubung, palang tertutup, emergency ON, event hardware, lalu Terputus tanpa papan fisik.",
    "Uji akhir Tahap 1-6 lolos memakai simulator, termasuk CRC, event terpisah, ACK alarm, dan fail_mode.",
    "Kompilasi firmware ESP32 dan Nano berhasil dengan peta pin sesuai skematik dan asumsi yang ditandai.",
    "Panel Serial menampilkan mode nyata dan status Terhubung ketika ESP32 digantikan simulator PTY.",
    "Event History dengan Sumber = Hardware dan Tipe Hardware = Semua Tipe menampilkan palang, emergency, alarm, dan heartbeat timeout.",
    "Badge berubah dari Simulasi ke Terputus saat simulator dimatikan, tanpa pernah mengaku Terhubung saat simulasi.",
    "Panel sumber kamera menampilkan kredensial contoh dalam bentuk bertopeng sehingga RTSP asli tidak terbuka di screenshot.",
]


def jalankan(perintah: dict) -> dict:
    hasil = subprocess.run(
        ["bash", "-lc", perintah["perintah"]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    gabungan = hasil.stdout + "\n" + hasil.stderr
    lulus = hasil.returncode == 0 and (
        not perintah["harapan"] or perintah["harapan"] in gabungan
    )
    isi = "\n".join(
        [
            f"# {perintah['nama']}",
            f"label: {perintah['label']}",
            f"waktu: {datetime.now().astimezone().isoformat(timespec='seconds')}",
            f"perintah: {perintah['perintah']}",
            f"exit_code: {hasil.returncode}",
            f"status: {'LULUS' if lulus else 'GAGAL'}",
            "catatan: bukti simulator atau kompilasi. Tidak ada uji hardware fisik.",
            "",
            "--- STDOUT / STDERR ---",
            gabungan.rstrip() or "(kosong)",
            "",
        ]
    )
    (BUKTI / perintah["file"]).write_text(isi, encoding="utf-8")
    return {
        "kunci": perintah["kunci"],
        "nama": perintah["nama"],
        "label": perintah["label"],
        "file": f"bukti/{perintah['file']}",
        "perintah": perintah["perintah"],
        "exit_code": hasil.returncode,
        "status": "LULUS" if lulus else "GAGAL",
        "harapan": perintah["harapan"] or "(exit code 0)",
    }


def versi_aplikasi() -> str:
    teks = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    cocok = re.search(r'__version__\s*=\s*"([^"]+)"', teks)
    return cocok.group(1) if cocok else "unknown"


def port_bebas() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as soket:
        soket.bind(("127.0.0.1", 0))
        return int(soket.getsockname()[1])


def tulis_laporan(waktu: str, versi: str, hasil: list[dict]) -> None:
    peta = {item["kunci"]: item for item in hasil}
    baris_status = "\n".join(
        f"| {item['nama']} | `{item['label']}` | {item['status']} | `{item['file']}` |"
        for item in hasil
    )
    caption_rows = "\n".join(
        f"{i}. {caption}" for i, caption in enumerate(CAPTION, start=1)
    )

    isi = f"""# Laporan bukti WA - integrasi hardware Tahap 1-6

- Versi aplikasi: `{versi}`
- Dibuat otomatis: `{waktu}`
- Folder artifact: `report/`
- Generator: `tools/generate_wa_report.py`
- Demo live: `report/demo/jalankan_demo.py`
- Keadaan uji: **simulator PTY, kompilasi firmware, dan tampilan UI**. **Belum ada uji hardware asli.**
- Pemicu alarm pada demo: **tombol emergency IO36 simulator**. Bukan objek Critical Zone asli dan bukan palang fisik.

## 1. Cara pakai

1. Jalankan generator bila ingin menyegarkan log:

   ```bash
   .venv/bin/python tools/generate_wa_report.py
   ```

2. Ambil 7 screenshot UI otomatis dengan Playwright:

   ```bash
   python3 tools/capture_wa_screenshots.py
   ```

   Hasil ada di `report/screenshot/01_badge_simulasi.png` sampai `report/screenshot/07_sumber_kamera_topeng.png`.

3. Jalankan demo manual bila ingin merekam layar atau mengulang jendela screenshot:

   ```bash
   .venv/bin/python report/demo/jalankan_demo.py
   ```

4. Buka `http://127.0.0.1:8000` saat demo manual berjalan. Ikuti jendela screenshot di terminal.
5. Kirim 7 screenshot ke WA sesuai urutan bagian 5. Samarkan dulu semua isi bagian 4.

## 2. Tujuh bukti terbaik

### Bukti 1 - Video/live demo alur lengkap

- **Label:** `simulator`
- **Apa dibuktikan terhadap skematik:** PC terhubung ke ESP32 lewat USB UART0. Perubahan `STATE` palang, emergency IO36, dan perintah `SET_ALARM` mengalir balik ke PC. UART1 LoRa dan UART2 MP3 menerima perintah dari PC lewat firmware yang sama.
- **Lokasi/perintah lengkap:** `report/demo/jalankan_demo.py`; log `bukti/00_demo_simulator.txt`; screenshot `screenshot/01_badge_simulasi.png` sampai `screenshot/07_sumber_kamera_topeng.png`; jalankan `.venv/bin/python report/demo/jalankan_demo.py`.
- **Langkah singkat tampil:** Jalankan demo, rekam layar browser dan terminal selama 30-45 detik. Biarkan terminal mencetak `PORT SIMULATOR`, `PALANG TERTUTUP`, `EMERGENCY ON`, `EVENT MUNCUL`, dan `SIMULATOR DITUTUP`.
- **Bagian layar disorot:** badge status di header, panel Serial, dan baris Event History. Di terminal, sorot enam baris status utama.
- **Caption WA:** {CAPTION[0]}

### Bukti 2 - Uji akhir Tahap 1-6

- **Label:** `simulator`
- **Apa dibuktikan terhadap skematik:** Frame protokol, status palang, dan output alarm sesuai kontrak firmware. Event hardware tersimpan terpisah dari event kendaraan sehingga statistik tidak berubah.
- **Lokasi/perintah lengkap:** `tools/test_end_to_end.py`; log `bukti/01_uji_akhir_simulator.txt`; jalankan `.venv/bin/python tools/test_end_to_end.py`.
- **Langkah singkat tampil:** Jalankan perintah. Tampilkan baris akhir `UJI AKHIR LULUS` bersama perintah di terminal yang sama.
- **Bagian layar disorot:** baris perintah dan baris `UJI AKHIR LULUS`. Jangan sorot path rumah atau nama pengguna.
- **Caption WA:** {CAPTION[1]}

### Bukti 3 - Kompilasi firmware dan peta pin

- **Label:** `kompilasi firmware`
- **Apa dibuktikan terhadap skematik:** ESP32 memakai IO34 `STATUS OPEN`, IO35 `STATUS CLOSE`, IO36 emergency, IO12 siren, UART1 LoRa, UART2 MP3. Nano memakai D2 siren, D3 buzzer, A0 mute, RX D9, TX D10. Pin tanpa keputusan diagram ditandai sebagai asumsi.
- **Lokasi/perintah lengkap:** `firmware/esp32_jpl`, `firmware/nano_loko`, `firmware/README.md`; log `bukti/02_protokol_crc_host.txt`, `bukti/03_kompilasi_esp32.txt`, `bukti/04_kompilasi_nano.txt`, `bukti/05_peta_pin_firmware.txt`.
- **Langkah singkat tampil:** Jalankan dua perintah `arduino-cli compile` dan uji `protocol_test.cpp`. Tampilkan ringkasan penggunaan flash/RAM dan baris `PROTOKOL FIRMWARE LULUS`.
- **Bagian layar disorot:** baris `Sketch uses`, `Global variables use`, dan baris frame `STATE|palang=1;alarm=0;seq=7*A6B7`.
- **Caption WA:** {CAPTION[2]}

### Bukti 4 - Panel Serial `Terhubung`

- **Label:** `tampilan UI`
- **Apa dibuktikan terhadap skematik:** Status `Terhubung` hanya muncul saat PC benar-benar menerima balasan dari simulator yang berperan sebagai ESP32 di USB UART0. Tombol uji tidak mengaku terhubung saat mode masih `Simulasi`.
- **Lokasi/perintah lengkap:** UI → `System Settings` → `Hardware & Komunikasi` → tab `Serial`. Screenshot: `screenshot/02_panel_serial_terhubung.png`. Log pendukung: `bukti/00_demo_simulator.txt`.
- **Langkah singkat tampil:** Saat terminal mencetak `MODE NYATA: Terhubung`, pilih mode `nyata` dan port yang tercetak. Klik `Uji Koneksi`, lalu tunggu badge berubah.
- **Bagian layar disorot:** `#hwStatus`, `#hwTestInfo`, `#stKom`, dropdown `hardwareMode`, dan field port. Tutup nomor port asli bila perlu.
- **Caption WA:** {CAPTION[3]}

### Bukti 5 - Event History sumber hardware

- **Label:** `tampilan UI`
- **Apa dibuktikan terhadap skematik:** Perubahan palang dari IO34/IO35, emergency IO36, dan perintah alarm ke IO12 tercatat sebagai event hardware. LoRa UART1 dan MP3 UART2 juga muncul sebagai `module_update`.
- **Lokasi/perintah lengkap:** UI → `Event History`; screenshot `screenshot/05_event_history_hardware.png`; log pendukung `bukti/00_demo_simulator.txt`.
- **Langkah singkat tampil:** Pilih `Sumber = Hardware`, `Tipe Hardware = Semua Tipe`, klik `Refresh`. Jangan pakai filter `Tipe Hardware` sebagai bukti karena filter itu punya ketidaksesuaian huruf besar/kecil.
- **Bagian layar disorot:** dropdown `#eventSumber` dan `#eventTipe`, lalu baris `palang_change`, `emergency_change`, `alarm_command_sent`, `alarm_command`, `module_update`, dan `heartbeat_timeout`.
- **Caption WA:** {CAPTION[4]}

### Bukti 6 - Badge `Simulasi` dan `Terputus`

- **Label:** `tampilan UI`
- **Apa dibuktikan terhadap skematik:** Aplikasi tidak memakai status `Terhubung` palsu. Saat simulator dimatikan, heartbeat timeout mengubah status menjadi `Terputus` dan menjalankan `fail_mode = alarm_off`.
- **Lokasi/perintah lengkap:** UI header `#hardwareBadge`, kartu Monitoring `#monitorModeBadge`, panel `#hwStatus`. Screenshot: `screenshot/01_badge_simulasi.png` dan `screenshot/06_badge_terputus.png`. Log pendukung: `bukti/00_demo_simulator.txt` dan `bukti/01_uji_akhir_simulator.txt`.
- **Langkah singkat tampil:** Screenshot pertama sebelum demo saat badge masih `Simulasi`. Screenshot kedua setelah terminal mencetak `SIMULATOR DITUTUP` dan badge berubah `Terputus`.
- **Bagian layar disorot:** badge `Simulasi` di screenshot awal dan badge `Terputus` di screenshot akhir. Bila digabung jadi satu gambar, beri label waktu.
- **Caption WA:** {CAPTION[5]}

### Bukti 7 - Kontrol sumber kamera bertopeng

- **Label:** `tampilan UI`
- **Apa dibuktikan terhadap skematik:** Sisi kamera/IP masih terpisah dari ESP32. Kredensial sumber tidak ikut tampil di UI karena `/api/config` memotong `user:password` sebelum dikirim ke browser.
- **Lokasi/perintah lengkap:** UI → `System Settings` → `Sumber Kamera`; screenshot `screenshot/07_sumber_kamera_topeng.png`. Demo menulis kredensial palsu `rtsp://demo:sandi@contoh.local/stream` ke file sementara, bukan `camera_source.json` asli.
- **Langkah singkat tampil:** Buka halaman `System Settings` saat demo berjalan. Perhatikan `Sumber tersimpan` pada kartu `Sumber Kamera`.
- **Bagian layar disorot:** nilai `rtsp://***:***@contoh.local/stream`, `ID kamera = CAM-DEMO`, dan `ID lokasi = LOKASI-DEMO`. Jangan biarkan nilai asli muncul.
- **Caption WA:** {CAPTION[6]}

## 3. Skenario demo berurutan 30-60 detik

Jalankan `.venv/bin/python report/demo/jalankan_demo.py`. Terminal yang dijalankan tanpa `--cepat` memberi jendela screenshot total sekitar 41 detik.

| Detik | Aksi di terminal/scripts | Yang harus tampil di UI | Screenshot | Caption satu kalimat |
|---|---|---|---|---|
| 00-04 | Simulator PTY hidup, aplikasi masih `hardware.mode = simulasi` | Badge `Simulasi` di header dan Monitoring | Badge awal | {CAPTION[5]} |
| 04-10 | `service.hardware.reconfigure(nyata)` memakai port PTY | Panel Serial `Terhubung`, mode `nyata` | Panel Serial | {CAPTION[3]} |
| 10-17 | `simulator.set_palang(True)` mengirim `STATE` | Palang `TERTUTUP`, sumber `hardware` | Monitor palang | Status palang berasal dari STATE simulator dan tampil sebagai TERTUTUP di mode nyata. |
| 17-25 | `simulator.set_emergency(True)` memicu `SET_ALARM`, `LORA_ALERT`, `MP3_PLAY` | Alarm ON setelah `ACK`; emergency tercatat | Alarm & Output | Alarm menyala dari emergency IO36 simulator setelah ACK diterima, bukan dari deteksi Critical Zone asli. |
| 25-33 | Refresh Event History dengan `Sumber = Hardware` | Baris `palang_change`, `emergency_change`, `alarm_command`, `module_update` | Event History | {CAPTION[4]} |
| 33-41 | `simulator.set_responsive(False)` mematikan balasan heartbeat | Badge `Terputus`, event `heartbeat_timeout` | Badge akhir | Badge berubah menjadi Terputus saat simulator dimatikan dan fail_mode tercatat. |

Ringkasan terminal yang diharapkan: `PORT SIMULATOR`, `STATUS AWAL: Simulasi`, `MODE NYATA: Terhubung`, `PALANG TERTUTUP`, `EMERGENCY ON`, `CEK EMERGENCY + MODUL LULUS`, `EVENT MUNCUL`, `SIMULATOR DITUTUP`, `DEMO SELESAI`.

## 4. Daftar wajib disamarkan sebelum kirim WA

- URL RTSP, HTTP, atau HLS lengkap, termasuk `user:password@host`.
- Password RTSP, token, API key, dan kredensial lainnya.
- Alamat ATCS: `atcs.example.go.id:1990` dan IP `192.0.2.10`.
- Path rumah atau folder pribadi, termasuk `$HOME/...`.
- Path penuh database, event, dan rekaman: `railway.db`, `events/`, `recordings/`, dan nama file hasil uji.
- ID kamera dan ID lokasi asli, termasuk `CAM-ASLI` dan `LOKASI-ASLI`. Pakai `CAM-DEMO` dan `LOKASI-DEMO` saat demo.
- Nama perangkat, nomor seri, dan port USB asli bila kebijakan internal melarang.
- Port PTY `/dev/pts/N` boleh ditutup menjadi `/dev/pts/*` bila ingin rapi.
- Path proyek internal boleh diganti `proyek/cctv-railway` di caption.

## 5. Urutan kirim WA dan caption

Kirim tepat 7 gambar atau 1 video pendek plus 7 caption ini, urut:

{caption_rows}

## 6. Larangan klaim

- Jangan tulis "sudah diuji di hardware asli".
- Jangan tulis "alarm dipicu deteksi objek Critical Zone asli". Alarm demo berasal dari emergency IO36 simulator.
- Jangan menampilkan `Terhubung` saat mode masih `Simulasi`.
- Jangan memakai filter `Tipe Hardware` sebagai bukti. Pakai `Sumber = Hardware` dan `Tipe Hardware = Semua Tipe`.
- Jangan menyembunyikan asumsi pin UART1/UART2, pin LoRa Nano, level aktif input, tegangan palang, atau format perintah MP3.

## 7. Status artifact otomatis

| Pemeriksaan | Label | Status | Log |
|---|---|---|---|
{baris_status}

Catatan: status di tabel ini berasal dari exit code dan teks penanda nyata. Bila ada `GAGAL`, perbaiki penyebabnya lalu jalankan ulang generator sebelum kirim WA.

---

Artifact ini dibuat tanpa koneksi ke perangkat fisik. Semua bukti berlabel `simulator`, `kompilasi firmware`, atau `tampilan UI`.
"""

    (REPORT / "LAPORAN_WA.md").write_text(isi, encoding="utf-8")


def tulis_checklist(waktu: str) -> None:
    isi = f"""# Checklist kirim WA

Dibuat: `{waktu}`. Pakai bersamaan dengan `LAPORAN_WA.md`.

## Sebelum kirim

- [ ] 7 file screenshot tersedia di `report/screenshot/`.
- [ ] Semua URL RTSP/HTTP/HLS sudah ditutup atau dihapus.
- [ ] `user:password@` tidak muncul di screenshot mana pun.
- [ ] Password, token, dan API key tidak muncul.
- [ ] `atcs.example.go.id:1990` dan `192.0.2.10` tidak muncul.
- [ ] Path `$HOME/...` tidak muncul.
- [ ] Path `railway.db`, `events/`, `recordings/`, dan nama file internal tidak muncul.
- [ ] ID kamera/lokasi asli diganti `CAM-DEMO` / `LOKASI-DEMO`.
- [ ] Tidak ada klaim uji hardware asli.
- [ ] Caption menyebut `simulator` untuk bukti simulator.
- [ ] Alarm demo disebut berasal dari emergency IO36 simulator.
- [ ] Event History memakai `Sumber = Hardware` dan `Tipe Hardware = Semua Tipe`.

## Urutan kirim

- [ ] 1. Video/live demo alur lengkap (`simulator`).
- [ ] 2. Uji akhir Tahap 1-6 (`simulator`).
- [ ] 3. Kompilasi firmware dan peta pin (`kompilasi firmware`).
- [ ] 4. Panel Serial `Terhubung` (`tampilan UI`).
- [ ] 5. Event History sumber hardware (`tampilan UI`).
- [ ] 6. Badge `Simulasi` dan `Terputus` (`tampilan UI`).
- [ ] 7. Kontrol sumber kamera bertopeng (`tampilan UI`).
"""
    (REPORT / "CHECKLIST_WA.md").write_text(isi, encoding="utf-8")


def main() -> int:
    REPORT.mkdir(parents=True, exist_ok=True)
    BUKTI.mkdir(parents=True, exist_ok=True)
    DEMO.mkdir(parents=True, exist_ok=True)

    waktu = datetime.now().astimezone().isoformat(timespec="seconds")
    versi = versi_aplikasi()
    hasil = []
    for perintah in PERINTAH:
        if perintah["kunci"] == "demo":
            perintah["perintah"] = (
                f"{PY} report/demo/jalankan_demo.py --cepat --port {port_bebas()}"
            )
        elif perintah["kunci"] == "screenshot":
            perintah["perintah"] = (
                f"{shutil.which('python3') or 'python3'} "
                f"tools/capture_wa_screenshots.py --port {port_bebas()}"
            )
        print(f"Menjalankan: {perintah['nama']} ...", flush=True)
        hasil.append(jalankan(perintah))

    tulis_laporan(waktu, versi, hasil)
    tulis_checklist(waktu)
    ringkasan = {
        "dibuat": waktu,
        "versi": versi,
        "mode_bukti": ["simulator", "kompilasi firmware", "tampilan UI"],
        "uji_hardware_fisik": False,
        "pemicu_alarm_demo": "emergency IO36 simulator",
        "laporan": "report/LAPORAN_WA.md",
        "checklist": "report/CHECKLIST_WA.md",
        "demo": "report/demo/jalankan_demo.py",
        "screenshot": "report/screenshot/",
        "pemeriksaan": hasil,
        "semua_lulus": all(item["status"] == "LULUS" for item in hasil),
    }
    RINGKASAN.write_text(
        json.dumps(ringkasan, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    gagal = [item["nama"] for item in hasil if item["status"] != "LULUS"]
    print(f"LAPORAN WA DIBUAT: report/LAPORAN_WA.md", flush=True)
    print(f"RINGKASAN: {len(hasil) - len(gagal)}/{len(hasil)} lulus", flush=True)
    if gagal:
        print("GAGAL: " + ", ".join(gagal), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
