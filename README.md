# Railway CCTV - Vehicle Zone Monitor

Dokumen lengkap proyek: deteksi kendaraan yang memasuki area virtual perlintasan
kereta api dari sumber CCTV. File ini merangkum spesifikasi, instalasi, cara
menjalankan, hasil pengujian, dan jawaban untuk pertanyaan yang muncul saat
diskusi proyek.

---

## Daftar isi

1. [Ringkasan proyek](#1-ringkasan-proyek)
2. [Spesifikasi kamera dan sumber gambar](#2-spesifikasi-kamera-dan-sumber-gambar)
3. [Arsitektur dan alur kerja](#3-arsitektur-dan-alur-kerja)
4. [Struktur folder](#4-struktur-folder)
5. [Instalasi](#5-instalasi)
6. [Video uji](#6-video-uji)
7. [Cara menjalankan](#7-cara-menjalankan)
8. [Opsi command line](#8-opsi-command-line)
9. [Zona virtual dan logika ALERT](#9-zona-virtual-dan-logika-alert)
10. [Tampilan hasil](#10-tampilan-hasil)
11. [Klasifikasi jenis kendaraan](#11-klasifikasi-jenis-kendaraan)
12. [Nilai confidence pada label](#12-nilai-confidence-pada-label)
13. [Kecepatan kendaraan](#13-kecepatan-kendaraan)
14. [YOLO: model atau algoritma](#14-yolo-model-atau-algoritma)
15. [Objek yang bisa dideteksi YOLO](#15-objek-yang-bisa-dideteksi-yolo)
16. [Koneksi RTSP untuk kamera asli](#16-koneksi-rtsp-untuk-kamera-asli)
17. [Performa dan akurasi](#17-performa-dan-akurasi)
18. [Status pengujian](#18-status-pengujian)
19. [Troubleshooting](#19-troubleshooting)
20. [Tanya-jawab siap pakai untuk senior](#20-tanya-jawab-siap-pakai-untuk-senior)
21. [Pengembangan berikutnya](#21-pengembangan-berikutnya)
22. [Aplikasi desktop (Linux dan Windows)](#22-aplikasi-desktop-linux-dan-windows)

---

## 1. Ringkasan proyek

Program Python untuk mendeteksi objek — mobil, motor, bus, truk, dan orang —
yang masuk ke area virtual di sekitar perlintasan kereta api. Program ini merupakan
bagian dari sistem CCTV perlintasan kereta api.

Fitur utama:

- Membaca video `.mov`/`.mp4`, webcam, atau stream RTSP lewat `cv2.VideoCapture`.
- Mendeteksi objek tiap frame memakai YOLOv8 Ultralytics (`yolov8n.pt`).
- Tracking ByteTrack (`model.track(persist=True)`) memberi ID unik per objek.
- Mengambil titik tengah bagian bawah bounding box sebagai titik acuan objek.
- Menguji titik acuan terhadap dua polygon zona dengan `cv2.pointPolygonTest`.
- Zona A (Warning, area pendekatan) berwarna kuning.
- Zona B (Critical, area rel dan jalan) berwarna merah.
- Bounding box hijau/kuning/merah berisi nama kelas, confidence, dan tracking ID.
- Overlay `LIVE`, `REC` saat menyimpan, status `CLEAR`/`OBSTRUCTION`, jumlah pelanggaran.
- Event masuk zona dicatat ke `events.csv`; crop objek disimpan ke folder `events/`.
- Koordinat zona ternormalisasi 0–1, otomatis dikonversi ke piksel sesuai resolusi frame.
- Tersedia preset zona untuk masing-masing video uji, dipilih otomatis dari nama file.
- Video hasil anotasi bisa disimpan lewat opsi `--save`.
- Aplikasi web PWA-friendly (FastAPI + HTML/JS) memakai backend deteksi yang sama.
- Event disimpan ke SQLite `railway.db`; statistik UI dihitung dari database itu.

Lokasi proyek:

```bash
$HOME/Documents/DEV/cctv-railway
```

---

## 2. Spesifikasi kamera dan sumber gambar

Kamera target produksi:

| Item | Spesifikasi |
|---|---|
| Jenis | Kamera IP PoE |
| Resolusi | 4MP, 2688 x 1520 |
| Pemasangan | Tiang setinggi 7 m |
| Akses | RTSP |
| Penggunaan akhir | Sistem CCTV perlintasan kereta api |

Untuk pengujian, sumber gambar sementara:

- File video `.mov` atau `.mp4` di folder `videos/`.
- Video YouTube yang sudah diunduh.
- Video dari Wikimedia Commons.
- Webcam lewat index kamera, misal `--source 0`.

Sumber bisa diganti kapan saja lewat `--source` tanpa mengubah kode. Untuk RTSP,
program sudah menyiapkan `cv2.CAP_FFMPEG`, buffer kecil, dan reconnect otomatis.

---

## 3. Arsitektur dan alur kerja

Pembagian tugas:

| Komponen | Tugas |
|---|---|
| YOLOv8 (`yolov8n.pt`, Ultralytics) | Deteksi, klasifikasi, confidence, dan tracking ID via ByteTrack |
| OpenCV | Baca video/RTSP, resize, gambar polygon dan bbox, uji titik, tulis video hasil |
| NumPy | Operasi array koordinat dan perhitungan FPS |

Alur satu frame:

1. Frame dibaca dari `cv2.VideoCapture`.
2. Frame diperkecil ke `--width` (default 1280). Video kecil tidak diperbesar.
3. `model.track(..., persist=True, tracker='bytetrack.yaml')` dijalankan dengan filter lima kelas.
4. Untuk tiap deteksi dihitung titik acuan: tengah bagian bawah bounding box.
5. Titik acuan diuji terhadap Zona B lebih dulu, lalu Zona A.
6. Zona B → status `OBSTRUCTION`, bbox merah, objek masuk event CSV.
7. Zona A saja → bbox kuning, event CSV tetap dicatat.
8. Di luar zona → bbox hijau.
9. Event baru dibuka saat tracking ID pertama kali masuk zona; durasi diisi saat keluar/hilang.
10. Polygon, bbox berisi ID, banner ALERT, `LIVE`, `REC`, dan HUD digambar ke frame.
11. Frame ditampilkan dan/atau ditulis ke `output.mp4`.

Fungsi utama di `railway_cctv.py`:

| Fungsi | Kegunaan |
|---|---|
| `resolve_preset()` | Memilih preset zona dari argumen atau nama sumber |
| `get_zone_arrays()` | Mengambil polygon ternormalisasi dari preset |
| `open_capture()` | Membuka file, webcam, atau URL RTSP |
| `resize_frame()` | Resize frame tanpa memperbesar video kecil |
| `normalized_to_pixels()` | Konversi koordinat 0–1 ke piksel |
| `bottom_center()` | Menghitung titik acuan kendaraan |
| `point_in_polygon()` | Uji titik dengan `cv2.pointPolygonTest` |
| `track_id_from_box()` | Ambil tracking ID dari hasil `model.track` |
| `process_frame()` | Deteksi, tracking, uji zona, event, dan overlay satu frame |
| `draw_zone()` | Gambar polygon semi-transparan dan label |
| `draw_detection()` | Gambar bbox, label, dan penanda titik acuan |
| `draw_alert_banner()` | Banner merah saat ada kendaraan di Zona B |
| `draw_hud()` | Panel zona, FPS, LIVE/REC, CLEAR/OBSTRUCTION, pelanggaran |
| `EventLogger` | Event masuk zona per ID, durasi, crop, dan nomor pelanggaran |
| `RekapWriter` | Rekap CSV per frame dan ringkasan JSON per jenis |
| `load_zones_config()` | Baca `zones.json` berisi zona tiap kamera |
| `select_zones_from_config()` | Pilih zona berdasarkan `--camera` atau `source_match` |
| `save_zone_entry()` | Simpan hasil kalibrasi satu kamera ke `zones.json` |
| `ZoneCollector` | Menampung klik titik dan seed auto-suggest |
| `suggest_zones_from_frame()` | Usulkan polygon dari mask segmentasi |
| `simplify_polygon()` | Sederhanakan mask menjadi maksimal 10 titik |
| `calibrate_zones()` | Mode klik polygon Zona A/B pada frame |
| `main()` | Loop video, argumen CLI, dan penulisan video keluaran |

---

## 4. Struktur folder

```text
cctv-railway/
├── main.py                    # entrypoint aplikasi web FastAPI
├── app/                       # backend modular + UI web
│   ├── config.py              # SOURCE, kamera, zona, path output
│   ├── detector.py            # thread YOLO + ByteTrack + MJPEG + state
│   ├── zone_logic.py          # polygon trapesium, pointPolygonTest, overlay
│   ├── event_store.py         # SQLite, tracker event, statistik, CSV
│   ├── api.py                 # rute API dan HTML
│   └── ui/                    # template HTML, CSS, JS, manifest PWA
├── railway_cctv.py            # program CLI deteksi, modular per fungsi
├── railway.db                 # database event aplikasi web
├── requirements.txt           # daftar library Python
├── README.md                  # dokumentasi lengkap (file ini)
├── zones.json                 # zona hasil kalibrasi per kamera
├── rail_seg.yaml              # konfigurasi dataset segmentasi zona
├── train_rail_seg.py          # latih model segmentasi area rel
├── yolov8n.pt                 # bobot YOLOv8 nano, sudah diunduh
├── rail_seg.pt                # bobot segmentasi, dibuat setelah training
├── tools/
│   └── prepare_frames.py      # ekstrak frame video untuk dataset
├── dataset/
│   └── README.md              # petunjuk label YOLO-seg
├── annotated_output.mp4       # contoh keluaran bila menjalankan --save default
├── hasil_uji.mp4              # hasil uji 250 frame dari video Wikimedia
└── videos/
    ├── yt_6I_EFT5iWSI.mp4     # CCTV vertikal, 12 s
    ├── yt_Z3pCcfNjZu0.mp4     # Hunting perlintasan, 171 s
    ├── yt_RDVK6hu3zsU.mp4     # CCTV Pramuka Raya, 229 s (default)
    ├── yt_QZviAqaiXAM.mp4     # Motor tabrak palang, 70 s
    ├── uji_perlintasan.webm   # video tambahan dari Wikimedia Commons
    ├── SOURCE.md              # atribusi dan link sumber video
    └── hasil/                 # contoh hasil anotasi 60 frame per video
        ├── hasil_6I_EFT5iWSI.mp4
        ├── hasil_Z3pCcfNjZu0.mp4
        ├── hasil_RDVK6hu3zsU.mp4
        └── hasil_QZviAqaiXAM.mp4
```

---

## 5. Instalasi

Panduan ini berlaku untuk Linux dan Windows 64-bit. Pilih satu jalur sesuai
sistem operasi, lalu ikuti berurutan. Semua perintah dijalankan dari terminal
dengan folder proyek sebagai direktori kerja.

### 5.1 Prasyarat

| Kebutuhan | Linux | Windows |
|---|---|---|
| Python | 3.11 sampai 3.13, disarankan 3.12 | installer resmi python.org, 64-bit, disarankan 3.12 |
| Git | `git` dari paket distro | Git for Windows |
| RAM | minimal 4 GB, disarankan 8 GB | sama |
| Ruang disk | sekitar 3 GB untuk venv, model, dan video | sama |
| GPU | tidak perlu, deteksi berjalan di CPU | tidak perlu |
| Internet | untuk instalasi dependensi pertama kali | sama |

Jangan memakai Python dari Microsoft Store. Path dan venv-nya sering membingungkan.
Pakai installer resmi dari https://www.python.org/downloads/windows/.

### 5.2 Linux (Ubuntu, Debian, Fedora, Arch)

**1. Paket sistem**

Ubuntu / Debian:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip libgl1 libglib2.0-0
```

Fedora:

```bash
sudo dnf install -y git python3 python3-pip mesa-libGL glib2
```

Arch:

```bash
sudo pacman -S --needed git python python-pip
```

`libgl1` atau `mesa-libGL` dibutuhkan OpenCV. Tanpa paket itu muncul error
`libGL.so.1: cannot open shared object file`.

**2. Clone repositori**

```bash
git clone https://github.com/ErlanggaBD/railway.git
cd railway
```

**3. Buat virtualenv dan pasang dependensi**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

Aktivasi hanya berlaku di terminal yang sedang dipakai. Setiap membuka terminal
baru, jalankan `source .venv/bin/activate` lagi.

Instalasi pertama mengunduh PyTorch dan OpenCV, jadi butuh waktu beberapa menit
dan koneksi internet stabil.

**4. Salin model dan video uji**

Berkas besar tidak ikut Git. Salin dari folder `cctv-app/`:

```bash
cp cctv-app/yolov8n.pt .
mkdir -p videos
cp cctv-app/videos/uji_perlintasan.webm videos/
```

**5. Cek instalasi**

```bash
python -c "import cv2, ultralytics, fastapi, serial; print('OK', cv2.__version__)"
```

Hasil yang benar misalnya `OK 4.12.0`. Kalau muncul `ModuleNotFoundError`,
virtualenv belum aktif.

### 5.3 Windows 10 / 11 64-bit

**1. Pasang Python**

Unduh installer Python 3.12 x64 dari python.org. Saat instalasi centang
**Add python.exe to PATH** dan **pip**. Setelah selesai, tutup terminal lalu buka
terminal baru supaya PATH terbaca.

Cek:

```powershell
py -3.12 --version
```

**2. Pasang Git for Windows**

Unduh dari https://git-scm.com/download/win. PowerShell bawaan Windows sudah cukup.
Git Bash opsional.

**3. Clone repositori**

PowerShell:

```powershell
cd $HOME\Documents
git clone https://github.com/ErlanggaBD/railway.git
cd railway
```

**4. Buat virtualenv**

PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Kalau muncul pesan `running scripts is disabled on this system`:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

CMD:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
```

**5. Pasang dependensi**

```powershell
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

PyTorch dari PyPI untuk Windows adalah build CPU, jadi tidak perlu CUDA. Unduhan
awal sekitar 300 sampai 500 MB. Jangan memakai index `+cu` kecuali komputer punya
GPU NVIDIA dan memang ingin CUDA.

**6. Salin model dan video uji**

PowerShell:

```powershell
Copy-Item cctv-app\yolov8n.pt .
New-Item -ItemType Directory -Force videos | Out-Null
Copy-Item cctv-app\videos\uji_perlintasan.webm videos\
```

CMD:

```bat
copy cctv-app\yolov8n.pt .
if not exist videos mkdir videos
copy cctv-app\videos\uji_perlintasan.webm videos\
```

**7. Cek instalasi**

```powershell
python -c "import cv2, ultralytics, fastapi, serial; print('OK', cv2.__version__)"
```

Jangan menyalin folder `.venv` dari Linux ke Windows atau sebaliknya. Virtualenv
tidak portabel antar sistem operasi. Buat baru di setiap komputer.

### 5.4 Berkas besar yang tidak ikut Git

`.gitignore` mengabaikan `*.pt`, `videos/`, `zones.json`, `camera_source.json`,
dan file database. Clone baru karena itu tidak berisi model dan video di root.
Salinan yang ikut repositori ada di folder `cctv-app/`.

Wajib disalin:

| Dari | Ke | Fungsi |
|---|---|---|
| `cctv-app/yolov8n.pt` | `yolov8n.pt` | bobot YOLO untuk deteksi |
| `cctv-app/videos/uji_perlintasan.webm` | `videos/uji_perlintasan.webm` | video uji bawaan |

Opsional:

- `videos/yt_RDVK6hu3zsU.mp4` dan tiga video YouTube lain tidak ada di repo.
  Taruh manual bila punya. Tanpa file itu, jalankan dengan
  `SOURCE=videos/uji_perlintasan.webm` atau isi kolom **Tembak IP**.
- `zones.json` belum ada pada clone baru. Aplikasi memakai satu zona kuning dan
  satu zona merah bawaan di memori. File baru ditulis setelah Anda menekan
  **Terapkan & Simpan** di halaman Zone Configuration. Salin file milik Anda bila
  ingin memakai zona hasil kalibrasi.
- `rail_seg.pt` hanya dibutuhkan untuk `--auto-zones`. Aplikasi web tidak
  memerlukannya.

### 5.5 Konfigurasi hardware

`settings.json` di repo memakai `hardware.mode: "nyata"` dan
`serial.port: "/dev/ttyUSB0"`. Nilai itu untuk mesin pengembangan Linux dengan
Arduino terpasang.

Di komputer baru tanpa Arduino, aplikasi tetap berjalan tetapi status hardware
menjadi **Terputus**. Ubah lewat halaman **System Settings**:

- Pilih mode **Simulasi** bila tidak memakai Arduino.
- Pilih **COMx** bila memakai Arduino di Windows.
- Pilih **/dev/ttyUSB0** atau **/dev/ttyACM0** bila memakai Arduino di Linux.

Akses port serial Linux butuh grup `dialout`:

```bash
sudo usermod -aG dialout $USER
```

Logout lalu login lagi setelah menjalankan perintah itu.

Di Windows, Arduino clone biasanya memakai chip CH340 atau CP2102. Kalau COM port
tidak muncul di Device Manager, pasang driver chip tersebut lebih dulu.

### 5.6 Isi requirements.txt

```text
opencv-python>=4.9
ultralytics>=8.3
numpy>=1.24
fastapi>=0.110
uvicorn[standard]>=0.29
jinja2>=3.1
pydantic>=2.6
httpx>=0.27
yt-dlp>=2025.1.1
imageio-ffmpeg>=0.6.0
pyyaml>=6.0
lap>=0.5.12
pyserial>=3.5
```

Catatan:

- `yolov8n.pt` disalin dari `cctv-app/`. Bila hilang, Ultralytics mencoba
  mengunduhnya otomatis, tetapi itu butuh internet.
- Deteksi memakai CPU. `torch.cuda.is_available()` tidak harus `True`.
- `ffmpeg` sistem tidak wajib. Binary dari `imageio-ffmpeg` cukup untuk konversi
  video dan unduhan `yt-dlp`.
- `pyserial` dipakai untuk komunikasi Arduino di `/dev/ttyUSB0` atau `COMx`.

---

## 6. Video uji

### 6.1 Empat video dari senior

Keempat video ada di folder `videos/` pada mesin pengembangan, tetapi tidak ikut
Git karena `.gitignore` mengabaikan seluruh folder `videos/`. Clone baru harus
menyalin video uji dari `cctv-app/videos/` (lihat bagian 5.4) atau menaruh file
video sendiri di `videos/`.

| # | File | Judul / isi | Durasi | Resolusi | Preset |
|---|---|---|---|---|---|
| 1 | `yt_6I_EFT5iWSI.mp4` | Lihat perlintasan kereta api dari CCTV, format vertikal | 12 s | 720 x 1280 | `shorts` |
| 2 | `yt_Z3pCcfNjZu0.mp4` | Hunting perlintasan kereta api di CCTV | 171 s | 1280 x 626 | `hunting` |
| 3 | `yt_RDVK6hu3zsU.mp4` | CCTV perlintasan KRL Jalan Pramuka Raya, Jakarta Pusat | 229 s | 1280 x 720 | `pramuka` |
| 4 | `yt_QZviAqaiXAM.mp4` | CCTV pengendara motor tabrak palang pintu perlintasan | 70 s | 400 x 226 | `motor_palang` |

Link asli:

1. https://youtube.com/shorts/6I_EFT5iWSI
2. https://youtu.be/Z3pCcfNjZu0
3. https://youtu.be/RDVK6hu3zsU
4. https://youtu.be/QZviAqaiXAM

Video diunduh sebagai aliran video H.264 tanpa audio agar bisa dibaca OpenCV.
Video nomor 1 awalnya berformat AV1 dan tidak bisa dibaca OpenCV, lalu dikonversi
ke H.264 dengan `imageio-ffmpeg`.

Perintah unduh yang dipakai:

```bash
source .venv/bin/activate
yt-dlp --no-playlist -f "bestvideo[ext=mp4][protocol^=https]/bestvideo[ext=mp4]/best" \
  -o "videos/yt_%(id)s.%(ext)s" "URL_YOUTUBE"
```

Konversi bila video gagal dibaca karena codec AV1/VP9:

```bash
.venv/bin/python - <<'PY'
import imageio_ffmpeg, subprocess
ff = imageio_ffmpeg.get_ffmpeg_exe()
subprocess.run([ff, "-y", "-i", "videos/yt_ID.mp4", "-c:v", "libx264",
                "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p",
                "videos/yt_ID_h264.mp4"], check=True)
PY
```

### 6.2 Video tambahan

`videos/uji_perlintasan.webm`:

- Judul: ED4M-0034 collides with car at railway crossing in Shcherbinka
- Sumber: Wikimedia Commons, lisensi public domain
- Resolusi 1280 x 720, 25 fps, sekitar 55 detik

Pada clone baru, file ini belum ada di `videos/`. Salin dari
`cctv-app/videos/uji_perlintasan.webm` seperti pada bagian 5.4.

Lisensi: public domain, sumber Wikimedia Commons. File atribusi asli
`videos/SOURCE.md` tidak ikut Git karena seluruh folder `videos/` diabaikan.

### 6.3 Catatan sumber video

- **Wikimedia Commons**: mudah, publik, tanpa login, umumnya langsung terbaca OpenCV.
- **Hugging Face**: tanpa login, tetapi dataset videonya besar, cocok untuk latih, bukan uji cepat.
- **Kaggle**: butuh akun dan API token `~/.kaggle/kaggle.json`, tidak dipakai di proyek ini.

---

## 7. Cara menjalankan

Jalankan dari folder proyek dengan virtualenv aktif. Perintah berbeda antara
Linux, PowerShell, dan CMD.

### 7.0 Aplikasi web (versi 1.4.4)

Backend deteksi dan UI dipisah. UI memakai FastAPI, HTML, CSS, dan JavaScript
tanpa CDN. Tujuh halaman navbar berisi data nyata: Monitoring, Event History,
Video Recording, Statistics, Zone Configuration, System Settings, dan Device
Health. Tidak ada halaman placeholder.

**Linux**

```bash
source .venv/bin/activate

# video uji yang sudah disalin pada langkah 5.2
SOURCE=videos/uji_perlintasan.webm python main.py

# tanpa kamera dan YOLO
DETECTION_ENABLED=0 python main.py

# sumber lain, misalnya RTSP
SOURCE="rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101" python main.py
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\Activate.ps1

# video uji
$env:SOURCE = "videos/uji_perlintasan.webm"
python main.py

# tanpa kamera dan YOLO
$env:DETECTION_ENABLED = "0"
python main.py
```

**Windows CMD**

```bat
.venv\Scripts\activate.bat

set SOURCE=videos/uji_perlintasan.webm
python main.py

set DETECTION_ENABLED=0
python main.py
```

Variabel lingkungan hanya berlaku di terminal yang sedang terbuka. Untuk kembali
ke nilai default, tutup terminal atau jalankan:

```powershell
Remove-Item Env:SOURCE
Remove-Item Env:DETECTION_ENABLED
```

```bat
set SOURCE=
set DETECTION_ENABLED=
```

Windows akan menampilkan permintaan izin firewall saat pertama kali. Pilih
**Allow access** untuk jaringan privat. Aplikasi hanya perlu diakses dari
komputer itu sendiri lewat `http://localhost:8000`.

Variabel lingkungan yang dipakai:

| Variabel | Default | Fungsi |
|---|---|---|
| `SOURCE` | `videos/yt_RDVK6hu3zsU.mp4` | file video atau URL RTSP |
| `CAMERA_ID` | `CAM_PRAMUKA` | kunci zona di `zones.json` |
| `LOCATION_ID` | `LC-001` | ID lokasi di header |
| `LOCATION_NAME` | `Perlintasan Jl. Stasiun` | nama lokasi di header |
| `YOLO_MODEL` | `yolov8n.pt` | bobot model |
| `DETECTION_ENABLED` | `1` | `0` = simulasi tanpa deteksi |
| `STREAM_WIDTH` | `960` | lebar frame MJPEG |

Palang dan mode sistem disimulasikan lewat tombol di halaman Monitoring atau
`POST /api/gate` dan `POST /api/mode`. Alarm hanya aktif bila palang TERTUTUP,
mode AKTIF, dan ada objek di Critical Zone. Jumlah objek tidak memengaruhi alarm.
Antarmuka I/O sengaja dipisah supaya mudah diganti GPIO/DI-DO nanti.

Halaman Zone Configuration memakai satu kotak kuning dan satu kotak merah sebagai
default. Tombol `＋ Kuning` dan `＋ Merah` menambah kotak; tombol `Hapus kotak`
menghapus kotak terpilih. Keempat titik sudut tiap kotak bebas digerakkan satu per
satu, dan geser bagian dalam polygon memindah seluruh kotak. Polygon disimpan
lengkap di `zones.json` dan dipakai detector tanpa restart setelah tombol
`Terapkan & Simpan`. CLI `railway_cctv.py` dan `gambar_zona.py` masih membaca
polygon pertama dari `zone_a`/`zone_b`.

Data aplikasi web:

```text
railway.db                    event SQLite aplikasi web
events/*_crop.jpg             crop objek saat masuk zona
events/*_clip.mp4             klip pendek di sekitar event
events/rekap_kendaraan.csv    hasil ekspor tombol Ekspor CSV
recordings/rekaman_*.mp4      rekaman beranotasi saat REC aktif
```

Folder `events/` dipakai bersama CLI, tetapi file `rekap_kendaraan.csv` di root
milik CLI. Ekspor dari UI menulis ke `events/rekap_kendaraan.csv` agar tidak
menimpa rekap lama.

### 7.1 Sumber kamera manual

Pada clone baru, video default `videos/yt_RDVK6hu3zsU.mp4` tidak ada karena file
itu tidak ikut Git. Monitoring akan kosong sampai Anda memilih sumber. Cara
tercepat: salin `cctv-app/videos/uji_perlintasan.webm` seperti pada langkah 5.4,
lalu jalankan dengan `SOURCE=videos/uji_perlintasan.webm` (Linux) atau
`$env:SOURCE = "videos/uji_perlintasan.webm"` (PowerShell).

Cara lain: ketik alamat kamera di kolom **Tembak IP** pada halaman Monitoring
atau Zone Configuration, lalu klik **Tembak IP** atau tekan `Enter`. Kedua kolom
memakai sumber yang sama.

Format yang diterima:

```text
rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101
https://host:1990/NamaKamera/index.m3u8
0                                      # webcam indeks 0
videos/uji_perlintasan.webm            # file lokal
```

Contoh URL publik ATCS Dishub Bandung untuk uji manual:

```text
https://atcs.example.go.id:1990/GedeBar/index.m3u8
https://atcs.example.go.id:1990/SumLembong/index.m3u8
```

Situs ATCS tidak menyediakan RTSP publik. Stream-nya HLS `.m3u8` lewat HTTPS
port `1990`. Pakai hanya stream yang terbuka untuk umum atau kamera yang Anda
kelola. Tombol REC merekam stream aktif yang sudah dianotasi ke `recordings/`.

Klik **Kosongkan** untuk menghapus tujuan alamat. Tombol itu menulis `""` ke
`sumber` di `camera_source.json`, jadi Monitoring kembali kosong setelah restart.
Kolom kosong lalu **Tembak IP** juga melakukan hal yang sama. Jangan menghapus
`camera_source.json` jika ingin tetap kosong. Bila file itu tidak ada, aplikasi
jatuh ke variabel lingkungan `SOURCE`, yaitu video default.

Untuk kamera IP lokal yang sudah terhubung ke switch, pastikan komputer dan
kamera satu jaringan dan RTSP aktif. Alamat tetap harus lengkap, bukan hanya IP:

```text
rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101
```

Kalau status tetap **Memeriksa…** setelah pembaruan kode, restart `python main.py`
lalu hard refresh browser dengan `Ctrl+Shift+R`. Sejak versi 1.4.4 aset UI
memakai network-first dan query versi.

Endpoint terkait:

```bash
curl http://localhost:8000/api/source
curl -X POST http://localhost:8000/api/source \
  -H 'Content-Type: application/json' \
  -d '{"source":"https://atcs.example.go.id:1990/GedeBar/index.m3u8","label":"Uji manual"}'
```

### 7.2 Halaman Event History, Video Recording, Device Health, System Settings

Keempat halaman navbar yang dulu kosong sekarang memakai data aplikasi:

- **Event History** — tabel event dari `railway.db`. Filter periode, tanggal,
  zona, jenis kendaraan, dan batas baris. Tombol ekspor memakai `/api/export`.
- **Video Recording** — daftar file `recordings/rekaman_*.mp4` dengan ukuran dan
  waktu. Tombol unduh memakai `/recordings/{filename}`. Tombol mulai/hentikan
  rekaman memakai endpoint yang sama dengan tombol REC di Monitoring.
- **Device Health** — status sumber kamera, AI engine, I/O, penyimpanan, suhu,
  palang, dan mode dari `/api/state`. Data diperbarui tiap dua detik.
- **System Settings** — versi aplikasi, lokasi, kamera, model, zona, dan path
  data dari `/api/config`. Kolom **Tembak IP** juga tersedia di halaman ini.

Kata sandi RTSP tidak dikirim ke halaman Settings. Endpoint `/api/config` dan
`/api/state` menyamarkan kredensial menjadi `rtsp://***:***@host/...`. Kolom
**Tembak IP** tetap memakai `/api/source` sehingga alamat asli bisa disunting.

File rekaman memakai codec `mp4v`. Browser belum tentu bisa memutarnya langsung.
Tombol **Unduh** tetap aman. Untuk pratinjau inline, rekaman perlu dikonversi ke
H.264.

Endpoint terkait:

```bash
curl 'http://localhost:8000/api/events?periode=7_hari&zona=CRITICAL&limit=100'
curl 'http://localhost:8000/api/events?tanggal=2026-11-24&jenis=Mobil'
curl http://localhost:8000/api/recordings
curl -O -J http://localhost:8000/recordings/rekaman_20261124_120000.mp4
curl http://localhost:8000/api/config
```

Jalankan satu per satu sesuai video yang ingin diuji:

**1. CCTV vertikal**
```bash
python railway_cctv.py --source videos/yt_6I_EFT5iWSI.mp4 --save --output hasil_1_short.mp4
```

**2. Hunting perlintasan**
```bash
python railway_cctv.py --source videos/yt_Z3pCcfNjZu0.mp4 --save --output hasil_2_hunting.mp4
```

**3. CCTV Pramuka Raya**
```bash
python railway_cctv.py --source videos/yt_RDVK6hu3zsU.mp4 --save --output hasil_3_pramuka.mp4
```

**4. Motor tabrak palang**
```bash
python railway_cctv.py --source videos/yt_QZviAqaiXAM.mp4 --save --output hasil_4_motor.mp4
```

Tanpa argumen, program memakai video nomor 3 sebagai default:

```bash
python railway_cctv.py
```

Tekan `q` atau ESC untuk keluar dari jendela video.

Server tanpa display:

```bash
python railway_cctv.py --source videos/yt_QZviAqaiXAM.mp4 --save --output hasil_4_motor.mp4 --no-show
```

Setiap proses menulis file berikut di folder kerja:

```text
output.mp4              video anotasi, nama bisa diganti lewat --output
events.csv              event masuk zona per tracking ID
events/                 crop objek saat pertama kali masuk zona
rekap_kendaraan.csv     rekap jumlah per jenis tiap frame
rekap_ringkasan.json    ringkasan total per jenis saat selesai
```

Perintah lain yang sering dipakai:

```bash
# lihat daftar preset
python railway_cctv.py --list-presets

# paksa preset zona tertentu
python railway_cctv.py --source video.mov --preset default

# ulang video terus-menerus
python railway_cctv.py --source video.mov --loop

# video tambahan Wikimedia
python railway_cctv.py --source videos/uji_perlintasan.webm
```

### 7.3 Kalibrasi zona per kamera

Posisi kamera tiap perlintasan berbeda. Karena itu zona tidak boleh memakai satu
koordinat tetap. Kalibrasi dilakukan sekali per kamera lewat jendela gambar.

Contoh untuk kamera `CAM1` memakai video uji:

```bash
python railway_cctv.py \
  --source videos/yt_RDVK6hu3zsU.mp4 \
  --calibrate --camera CAM1
```

Untuk kamera RTSP:

```bash
python railway_cctv.py \
  --source "rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101" \
  --calibrate --camera CAM1
```

Jika frame pertama bukan sudut yang diinginkan, pilih frame lain:

```bash
python railway_cctv.py \
  --source videos/yt_Z3pCcfNjZu0.mp4 \
  --calibrate --camera CAM2 --frame-index 800
```

Kunci saat jendela kalibrasi terbuka:

| Kunci | Fungsi |
|---|---|
| Klik kiri | Tambah titik pada zona aktif |
| `B` | Aktifkan Zona B merah |
| `A` | Aktifkan Zona A kuning |
| `Enter` atau `S` | Simpan kedua zona ke `zones.json` |
| `U` | Hapus titik terakhir pada zona aktif |
| `R` | Reset zona aktif |
| `Q` atau ESC | Keluar tanpa menyimpan |

Urutan yang disarankan:

1. Tekan `B`.
2. Klik titik mengikuti jalur rel. Ini Zona B merah, area kritikal.
3. Tekan `A`.
4. Klik titik di area pendekatan di luar rel. Ini Zona A kuning.
5. Tekan `Enter` untuk menyimpan.

Polygon boleh lebih dari empat titik. Gunakan 6–10 titik bila rel tampak miring
atau melengkung akibat perspektif kamera. Minimal tiga titik diperlukan per zona.

Setelah tersimpan, jalankan deteksi normal dengan ID kamera yang sama:

```bash
python railway_cctv.py \
  --source videos/yt_RDVK6hu3zsU.mp4 \
  --camera CAM1 --save --output hasil_cam1.mp4
```

Tanpa `--camera`, program mencocokkan `source_match` di `zones.json` dengan nama
file atau URL sumber. Entri `zones.json` menang atas preset bawaan.

### 7.4 Auto-suggest zona dari segmentasi

YOLO deteksi bawaan tidak punya kelas rel. Untuk membuat zona otomatis, program
memakai model segmentasi terpisah. Model ini dilatih untuk dua kelas:

- `track_area` -> Zona B merah, koridor rel.
- `approach_area` -> Zona A kuning, area pendekatan.

Model tidak dijalankan tiap frame deteksi. Model hanya dipakai saat kalibrasi.

Siapkan dataset:

```bash
python tools/prepare_frames.py --every 30 --limit 200
```

Salin gambar ke `dataset/images/train` dan `dataset/images/val`.
Beri label polygon YOLO-seg di `dataset/labels/train` dan `dataset/labels/val`.
Ikuti `dataset/README.md`.

Latih model:

```bash
python train_rail_seg.py --epochs 100 --imgsz 640
```

Bobot biasanya ada di:

```text
runs/segment/rail_seg/weights/best.pt
```

`train_rail_seg.py` berhenti lebih awal bila gambar atau label belum ada.

Jalankan auto-suggest:

```bash
python railway_cctv.py \
  --source videos/yt_RDVK6hu3zsU.mp4 \
  --auto-zones \
  --camera CAM1 \
  --seg-model runs/segment/rail_seg/weights/best.pt
```

Alurnya:

1. Program mengambil satu frame dari `--source` atau `--frame-index`.
2. Model segmentasi menghasilkan mask `track_area` dan `approach_area`.
3. Mask diubah menjadi polygon sederhana, maksimal 10 titik.
4. Polygon muncul sebagai titik awal di jendela kalibrasi.
5. Anda periksa dan edit titik dengan mouse, `A/B`, `U`, `R`.
6. `Enter` atau `S` menyimpan ke `zones.json`.
7. `Q/ESC` membatalkan.

Opsi terkait: `--seg-model`, `--seg-conf`, `--seg-imgsz`.
Default `--seg-model` adalah `rail_seg.pt` di folder proyek.

Jika satu kelas tidak terdeteksi, program otomatis mencoba conf 0.10 lalu imgsz
320. Bila masih gagal, program memberi `[WARN]`.
Zona yang tidak terdeteksi tetap harus diklik manual.
Polygon hasil model tidak disimpan sebelum Anda menekan `Enter` atau `S`.

Status palang tidak dicek. ALERT tetap hanya berdasarkan titik acuan di Zona B.

---

### 7.5 Antarmuka hardware - Tahap 1

Tahap 1 menyiapkan protokol dan link serial. Deteksi, zona, statistik, event
kendaraan, dan rekaman belum diubah. Mode default tetap `simulasi`.

Semua parameter hardware ada di satu file `settings.json`. Contoh parameter:
`hardware.mode`, `hardware.fail_mode`, `serial.port`, `serial.baudrate`,
`heartbeat.interval`, `heartbeat.timeout`, pin ESP32, pin Nano, dan delay.
Tidak ada parameter hardware yang hardcode di `app/protocol.py` atau
`app/serial_link.py`.

Status koneksi hanya tiga nilai: `Terhubung`, `Terputus`, `Simulasi`.
Mode simulasi selalu memakai label `Simulasi`. Status `Terhubung` hanya muncul
bila port serial benar-benar terbuka. Panel hardware tersedia di System Settings.

#### Format frame

Satu frame adalah satu baris teks ASCII:

```
TYPE|k=v;...*CS
```

- `TYPE` salah satu dari `STATE`, `HEART`, `MODULE`, `ACK`, `CMD`, `PING`, `PONG`.
- Field wajib: `STATE` → `palang`, `alarm`; `HEART` → `seq`;
  `MODULE` → `module`, `status`; `ACK` → `cmd`, `status`; `CMD` → `cmd`.
- `PING` dan `PONG` boleh tanpa field, tetapi tetap memakai `|`.
- `CS` = CRC16-CCITT-FALSE, 4 digit hex huruf besar, dihitung dari teks
  sebelum `*`. Parameter CRC: poly `0x1021`, init `0xFFFF`, tanpa refleksi,
  xorout `0x0000`.
- Vektor uji CRC: `crc16_ccitt(b"123456789") == 0x29B1`.
- Encode dan decode hanya ada di `app/protocol.py`.

Contoh frame:

```
STATE|palang=tertutup;alarm=1;zone=critical*C63C
```

CRC pada contoh itu dihitung dari field persis seperti di atas.

#### Heartbeat dan `fail_mode`

PC mengirim `PING` atau `HEART` tiap `heartbeat.interval`. Hubungan dinyatakan
`Terputus` bila tidak ada frame diterima selama `heartbeat.timeout`.

Saat heartbeat putus, `SerialLink` mengeluarkan event hardware
`heartbeat_timeout` dan `alarm_command`. Nilai `alarm_command` mengikuti
`hardware.fail_mode`:

- `alarm_off` — default, alarm tidak dinyalakan karena komunikasi putus.
- `alarm_on` — alarm dinyalakan saat komunikasi putus.

Pilihan ini masih pertanyaan terbuka untuk senior. Tahap 1 hanya menyiapkan
opsi dan event. Eksekusi alarm ke perangkat ada di Tahap 3. Event hardware
akan tersimpan di tabel terpisah `hardware_events` pada Tahap 2, agar
statistik kendaraan di tabel `events` tidak berubah.

#### Wiring sinyal palang

Sinyal palang di diagram bisa berupa `12/24 V`. Sinyal itu **wajib** lewat
optocoupler atau pembagi tegangan sebelum masuk ESP32. Tidak ada sinyal
palang yang disambungkan langsung ke pin ESP32. Pastikan ground PC, ESP32,
dan sumber sinyal palang mengikuti skema isolasi yang disetujui.

Rincian pin ada di `settings.json` dan `firmware/README.md`. Pin UART1 LoRa
(TX 17, RX 16), UART2 MP3 (TX 26, RX 25), dan pin LoRa Nano (RX D9, TX D10)
memakai default asumsi karena belum ada di diagram. Field `_asumsi` di
`settings.json` menandainya.

#### Cara uji Tahap 1

```bash
.venv/bin/python -m py_compile app/protocol.py app/serial_link.py
.venv/bin/python - <<'PY'
from app.protocol import ProtocolError, crc16_ccitt, decode, encode, format_from_mapping
from app.serial_link import SerialLink, list_ports, load_settings

assert crc16_ccitt(b"123456789") == 0x29B1

settings = load_settings()
fmt = format_from_mapping(settings["protocol"])
frame = encode("STATE", {"palang": "tertutup", "alarm": 1, "zone": "critical"}, fmt=fmt)
pesan = decode(frame, fmt=fmt)
assert pesan.type == "STATE"
assert pesan.fields["palang"] == "tertutup"

rusak = frame[:-1] + ("0" if frame[-1] != "0" else "1")
try:
    decode(rusak, fmt=fmt)
except ProtocolError:
    pass
else:
    raise AssertionError("CRC salah tidak ditolak")

events = []
status = []
link = SerialLink(on_event=events.append, on_status=status.append)
link.start()
assert link.status == "Simulasi"
link.inject("PING", {"seq": "1"})
link.stop()

print("port:", list_ports())
print("status:", status)
print("event:", events)
PY
```

Uji heartbeat timeout tanpa hardware:

```bash
.venv/bin/python - <<'PY'
import copy
import time

from app.serial_link import SerialLink, load_settings

cfg = copy.deepcopy(load_settings())
cfg["hardware"]["mode"] = "nyata"
cfg["serial"]["port"] = "FAKE"
cfg["serial"]["reconnect"]["enabled"] = False
cfg["heartbeat"]["interval"] = 0.05
cfg["heartbeat"]["timeout"] = 0.2

class FakeSerial:
    is_open = True

    def write(self, data):
        return None

    def flush(self):
        return None

    def readline(self):
        return b""

    def close(self):
        self.is_open = False

events = []
status = []
link = SerialLink(cfg, on_event=events.append, on_status=status.append)
link._open_port = lambda: setattr(link, "_serial", FakeSerial())
link.start()
time.sleep(0.6)
link.stop()

assert [e["type"] for e in events] == [
    "link_connected",
    "heartbeat_timeout",
    "alarm_command",
]
assert status == ["Terhubung", "Terputus"]
assert [e["command"] for e in events if e["type"] == "alarm_command"] == ["alarm_off"]
print("heartbeat OK")
PY
```

Tanpa pyserial, perintah `list_ports()` mengeluarkan pesan
`pyserial belum terpasang`. Pasang dependency dengan
`.venv/bin/pip install -r requirements.txt`.

### 7.6 Integrasi hardware - Tahap 2 sampai 6

- Tahap 2: event hardware tersimpan di tabel `hardware_events`, terpisah dari
  `events`. Event History menampilkan kedua sumber dengan kolom **Sumber** dan
  **Jenis / Tipe**. Statistik kendaraan tidak berubah.
- Tahap 3: `app/hardware.py` menghubungkan `SerialLink`, `DetectionService`, dan
  `EventStore`. Di mode nyata, palang berasal dari `STATE` ESP32 dan toggle UI
  diabaikan. Alarm Existing menyala hanya setelah `ACK` diterima. Saat
  heartbeat putus, `fail_mode` dijalankan dan tercatat sebagai event.
- Tahap 4: endpoint `/api/settings`, `/api/ports`, `/api/hardware`, dan
  `/api/hardware/test`. Panel **Hardware & Komunikasi** memuat tab Serial,
  LoRa, dan Alarm & Output. Badge status di header dan Monitoring selalu
  memakai `Terhubung`, `Terputus`, atau `Simulasi`.
- Tahap 5: firmware ESP32 dan Nano ada di `firmware/`. Library protokol bersama
  ada di `firmware/libraries/RailwayProtocol`. Kompilasi memakai `arduino-cli`.
- Tahap 6: `tools/serial_simulator.py` membuat ESP32 palsu lewat PTY. Uji akhir
  tanpa hardware ada di `tools/test_end_to_end.py`.

Uji seluruh tahap:

```bash
.venv/bin/python -m py_compile app/*.py tools/*.py
node --check app/ui/static/app.js
g++ -std=c++17 -Wall -Wextra tools/protocol_test.cpp -o /tmp/opencode/protocol_test
/tmp/opencode/protocol_test
arduino-cli compile --fqbn esp32:esp32:esp32 \
  --libraries firmware/libraries firmware/esp32_jpl
arduino-cli compile --fqbn arduino:avr:nano:cpu=atmega328 \
  --libraries firmware/libraries firmware/nano_loko
.venv/bin/python tools/test_end_to_end.py
```

Simulator manual:

```bash
python tools/serial_simulator.py
# salin port yang tercetak ke serial.port di settings.json
# ubah hardware.mode menjadi "nyata" hanya setelah wiring aman
```

---

## 8. Opsi command line

| Opsi | Default | Keterangan |
|---|---|---|
| `--source` | `videos/yt_RDVK6hu3zsU.mp4` | Path video, index kamera (`0`), atau URL RTSP/HTTP |
| `--model` | `yolov8n.pt` | Bobot YOLO; `yolov8s.pt` lebih akurat tapi lebih lambat |
| `--conf` | `0.35` | Ambang confidence deteksi |
| `--imgsz` | `960` | Ukuran inference YOLO; naikkan untuk objek kecil |
| `--width` | `1280` | Lebar frame diproses; `0` = resolusi asli. Video kecil tidak diperbesar |
| `--save` | mati | Simpan video hasil anotasi |
| `--output` | `annotated_output.mp4` | Path video keluaran |
| `--no-show` | mati | Tanpa jendela video, untuk server headless |
| `--loop` | mati | Ulangi video file dari awal |
| `--preset` | `auto` | `auto`, `default`, `shorts`, `hunting`, `pramuka`, `motor_palang` |
| `--list-presets` | - | Cetak daftar preset lalu keluar |
| `--calibrate` | mati | Mode klik titik untuk membuat polygon zona |
| `--camera` | tidak ada | ID kamera di `zones.json`, misalnya `CAM1` |
| `--zones` | `zones.json` | File JSON berisi zona hasil kalibrasi |
| `--frame-index` | `0` | Frame yang dipakai saat `--calibrate` |
| `--auto-zones` | mati | Usulkan zona dari segmentasi, lalu setujui |
| `--seg-model` | `rail_seg.pt` | Bobot segmentasi untuk `--auto-zones` |
| `--seg-conf` | `0.50` | Ambang confidence mask segmentasi |
| `--seg-imgsz` | `640` | Ukuran inference model segmentasi |

---

## 9. Zona virtual dan logika ALERT

Koordinat dua polygon memakai nilai ternormalisasi 0–1. Konversi ke piksel
dilakukan setiap frame berdasarkan resolusi frame aktual. Karena itu zona tetap
valid untuk video 400 x 226, 720 x 1280, 1280 x 720, dan nanti RTSP 2688 x 1520.

Titik acuan kendaraan = tengah bagian bawah bounding box, dihitung fungsi
`bottom_center(x1, y1, x2, y2)`.

Uji posisi:

```python
cv2.pointPolygonTest(polygon, (x, y), measureDist=False) >= 0
```

Titik tepat di tepi polygon dihitung berada di dalam.

Preset dibuat dari sebaran titik acuan kendaraan pada tiap video.

| Preset | Zona A (kuning, warning) | Zona B (merah, critical) |
|---|---|---|
| `default` | `[0.08,0.32] [0.92,0.32] [0.98,0.93] [0.02,0.93]` | `[0.20,0.50] [0.80,0.50] [0.88,0.84] [0.12,0.84]` |
| `shorts` | `[0.00,0.45] [1.00,0.45] [1.00,0.88] [0.00,0.88]` | `[0.00,0.60] [0.32,0.60] [0.32,0.76] [0.00,0.76]` |
| `hunting` | `[0.20,0.55] [0.90,0.55] [0.95,0.99] [0.15,0.99]` | `[0.32,0.73] [0.72,0.73] [0.76,0.94] [0.28,0.94]` |
| `pramuka` | `[0.03,0.50] [0.97,0.50] [0.99,0.99] [0.01,0.99]` | `[0.15,0.72] [0.90,0.72] [0.93,0.92] [0.12,0.92]` |
| `motor_palang` | `[0.40,0.02] [0.95,0.02] [0.98,0.35] [0.35,0.35]` | `[0.55,0.12] [0.80,0.12] [0.82,0.24] [0.52,0.24]` |

Preset `default` adalah koordinat dari spesifikasi awal proyek. Preset lain
disesuaikan dengan sudut pandang tiap video CCTV.

Pemilihan preset:

- `--preset auto` mencocokkan ID video di `SOURCE_PRESETS`.
- Sumber tanpa ID yang dikenal, termasuk RTSP, memakai `default`.
- `--preset <nama>` memaksa preset tertentu.

### 9.1 Zona hasil kalibrasi (`zones.json`)

Preset bawaan hanya contoh. Untuk kamera asli, gunakan `zones.json`.
Isinya satu objek JSON dengan satu entri per kamera:

```json
{
  "CAM1": {
    "title": "Pintu perlintasan A",
    "source_match": "rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101",
    "zone_a": [[0.12, 0.40], [0.88, 0.40], [0.94, 0.97], [0.06, 0.97]],
    "zone_b": [[0.18, 0.52], [0.36, 0.48], [0.69, 0.48], [0.85, 0.55],
               [0.82, 0.92], [0.20, 0.92]]
  }
}
```

Arti field:

| Field | Fungsi |
|---|---|
| `CAM1` | ID kamera, dipanggil lewat `--camera CAM1` |
| `title` | Nama tampilan di HUD |
| `source_match` | Nama file atau URL yang dicocokkan otomatis bila `--camera` tidak dipakai |
| `zone_a` | Polygon kuning untuk area pendekatan di luar rel |
| `zone_b` | Polygon merah untuk area sepanjang rel |

Urutan pemilihan zona:

1. Bila `--camera CAM1` diberikan, program memakai entri `CAM1`.
2. Tanpa `--camera`, program mencari `source_match` yang cocok dengan sumber.
3. Bila tidak ada entri cocok, program jatuh ke preset bawaan.

Bentuk polygon mengikuti kebutuhan lokasi:

- Zona B merah dibuat jalur sempit mengikuti rel, bukan kotak besar.
- Zona A kuning dibuat di luar jalur rel, misalnya area jalan menjelang palang.
- Titik boleh lebih dari empat agar mengikuti rel yang miring atau berperspektif.
- Koordinat tetap 0–1, jadi aman untuk 2688 x 1520 maupun 1280 x 720.
- Zona B tetap dicek lebih dulu bila dua polygon saling overlap.

File `zones.json` saat ini berisi empat entri template: `CAM1` sampai `CAM4`.
Entri tersebut disalin dari preset video uji. Kalibrasi ulang dengan
`--calibrate --camera <ID>` sebelum dipakai pada kamera produksi.

Aturan ALERT:

- Zona B dicek lebih dulu.
- Kendaraan di Zona B selalu berstatus ALERT walaupun titiknya juga ada di Zona A.
- Kendaraan hanya di Zona A berstatus warning, bbox tetap hijau.
- Di luar kedua zona, tidak ada status khusus.

Untuk video uji, ubah koordinat di `ZONE_PRESETS` bagian atas `railway_cctv.py`.
Untuk kamera produksi, pakai `--calibrate` atau edit `zones.json`; jangan ubah kode.
Menambah preset baru tetap bisa dilakukan lewat `ZONE_PRESETS`, lalu daftarkan
ID videonya di `SOURCE_PRESETS` bila ingin terpilih otomatis.

---

## 10. Tampilan hasil

- Zona A: polygon kuning semi-transparan + label `ZONA A - WARNING`.
- Zona B: polygon merah semi-transparan + label `ZONA B - CRITICAL`.
- Di luar zona: bbox hijau + label `car 0.87 ID:12`.
- Di Zona A: bbox kuning + label kelas, confidence, dan tracking ID.
- Di Zona B: bbox merah tebal + label kelas, confidence, dan tracking ID.
- Titik acuan ditandai lingkaran kecil di bawah tengah bbox.
- Banner merah: `ALERT - <n> KENDARAAN DI ZONA B`.
- Kiri atas: `LIVE`; `REC` muncul saat opsi `--save` aktif.
- Panel kanan: status `CLEAR`/`OBSTRUCTION`, jumlah pelanggaran, FPS, dan jumlah per zona.

Kelompok warna memakai format BGR OpenCV:

```python
COLOR_ZONE_A = (0, 255, 255)   # kuning
COLOR_ZONE_B = (0, 0, 255)     # merah
COLOR_OK     = (0, 255, 0)     # hijau
COLOR_ALERT  = (0, 0, 255)     # merah
```

---

## 11. Klasifikasi jenis kendaraan

Program sudah mengklasifikasikan objek. Setiap bounding box diberi label kelas,
confidence, dan tracking ID, misalnya `truck 0.87 ID:14`.

Kelas yang dihitung:

| ID COCO | Nama di program | Arti |
|---|---|---|
| 2 | `car` | mobil |
| 3 | `motorcycle` | motor |
| 5 | `bus` | bus |
| 7 | `truck` | truk |
| 0 | `person` | orang |

Filter ada di konstanta:

```python
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 0: "person"}
```

Klasifikasi ini berasal dari model YOLO yang sama dengan deteksi, bukan model
terpisah. Satu proses melakukan deteksi sekaligus klasifikasi.

Yang belum bisa:

- Sepeda belum dihitung karena tidak masuk daftar kelas aktif. Bisa ditambah
  lewat ID COCO 1 bila diperlukan.
- Membedakan subjenis seperti SUV, hatchback, atau pickup secara khusus.
- Membaca merek, warna, atau nomor plat.
- Mengetahui arah gerak atau kecepatan.
- Menghitung kendaraan yang tidak terlihat karena terhalang objek lain.

Untuk mengubah kelas yang dihitung, edit `VEHICLE_CLASSES`. Untuk objek di luar
COCO, dibutuhkan model yang dilatih khusus.

---

## 12. Nilai confidence pada label

Angka seperti `0.75` pada label adalah **confidence score** dari YOLO.

Artinya: model memperkirakan kotak tersebut berisi objek dengan keyakinan
sekitar 75% untuk kelas yang tertulis. Contoh `car 0.75` berarti model yakin
75% bahwa objek di kotak itu adalah mobil.

Yang perlu dipahami:

- Skor berkisar 0–1.
- Bukan akurasi sistem secara keseluruhan.
- Bukan persentase kecepatan, jarak, atau peluang benar secara matematis.
- Model tetap bisa salah walaupun skornya tinggi.

Program membuang deteksi dengan skor di bawah `--conf`, default `0.35`.

Pedoman praktis:

| Nilai | Interpretasi |
|---|---|
| < 0.5 | Sering mengandung false detection |
| 0.5 – 0.8 | Umum untuk CCTV dengan objek agak jauh |
| 0.75 | Tidak rendah; tergolong sedang–baik |
| > 0.9 | Sangat ketat; objek kecil bisa terlewat |

Contoh penyesuaian:

```bash
# alarm lebih selektif
python railway_cctv.py --source videos/yt_6I_EFT5iWSI.mp4 --conf 0.6

# kendaraan kecil sering terlewat
python railway_cctv.py --source videos/yt_6I_EFT5iWSI.mp4 --conf 0.25
```

Rekomendasi proyek ini: biarkan `--conf 0.35` agar kendaraan tetap tampil, lalu
gunakan Zona B untuk memicu ALERT.

---

## 13. Kecepatan kendaraan

**YOLO tidak bisa mendeteksi kecepatan.** YOLO hanya melakukan deteksi dan
klasifikasi per frame. Tidak ada informasi kecepatan di modelnya.

Program saat ini juga belum menghitung kecepatan.

Untuk menambahkan estimasi kecepatan pada CCTV:

1. Beri ID tracking pada tiap kendaraan, misalnya ByteTrack atau DeepSORT, agar
   posisinya bisa diikuti antar-frame.
2. Hitung perpindahan titik acuan tiap detik.
3. Ubah piksel menjadi meter memakai kalibrasi kamera, misalnya
   `cv2.findHomography` dengan empat titik jarak nyata di jalan atau rel.
4. Kecepatan = jarak tempuh (meter) dibagi waktu (detik).

Tanpa kalibrasi, hasil hanya berupa piksel per detik, bukan km/jam.

Alternatif lain:

- **Optical flow** seperti Farneback atau Lucas-Kanade: mengukur gerak piksel,
  tetap memerlukan kalibrasi agar menjadi km/jam.
- **Model deep learning end-to-end** untuk estimasi kecepatan dari video: ada,
  tetapi memerlukan data latih berisi kecepatan sebenarnya.
- **Radar atau Lidar Doppler**: mengukur kecepatan secara langsung, bukan memakai
  kamera atau YOLO.

Untuk kamera di tiang 7 m, kalibrasi bisa memakai sudut pandang kamera dan
jarak referensi di lapangan, atau empat titik penanda jarak yang terlihat di frame.

---

## 14. YOLO: model atau algoritma

Jawaban singkat: keduanya, tergantung konteks.

| Istilah | Arti |
|---|---|
| YOLO | Algoritma/arsitektur deteksi objek, kepanjangan "You Only Look Once" |
| YOLOv5, YOLOv8, YOLOv11 | Versi keluarga arsitektur YOLO |
| `yolov8n.pt` | Model hasil latih dari arsitektur YOLOv8 nano, berupa bobot yang dipakai program |
| Ultralytics | Library yang menyediakan implementasi, alat latih, dan API untuk menjalankan YOLO |

Analogi: YOLO itu resep, `yolov8n.pt` itu hasil masakannya, Ultralytics itu alat dapurnya.

Model yang dipakai proyek ini adalah YOLOv8 nano karena paling ringan dan cepat.
Model lebih besar seperti `yolov8s.pt` bisa dipakai lewat `--model` bila akurasi
lebih penting daripada kecepatan.

---

## 15. Objek yang bisa dideteksi YOLO

`yolov8n.pt` bawaan dilatih pada dataset COCO yang berisi 80 kelas objek.

Contoh kelas:

- Orang: `person`
- Kendaraan: `bicycle`, `car`, `motorcycle`, `bus`, `train`, `truck`, `boat`, `airplane`
- Hewan: `cat`, `dog`, `horse`, `cow`, `sheep`, `elephant`, `zebra`, `giraffe`, dll
- Perabot dan elektronik: `chair`, `couch`, `bed`, `dining table`, `laptop`,
  `cell phone`, `keyboard`, `mouse`, `tv`, dll
- Makanan: `apple`, `banana`, `sandwich`, `pizza`, `cake`, `donut`, dll
- Barang lain: `backpack`, `umbrella`, `bottle`, `cup`, `fork`, `knife`,
  `sports ball`, dll

Cara melihat daftar lengkap:

```bash
cd $HOME/Documents/DEV/cctv-railway
.venv/bin/python -c "from ultralytics import YOLO; print(YOLO('yolov8n.pt').names)"
```

Program ini sengaja hanya memakai empat kelas kendaraan: `car`, `motorcycle`,
`bus`, `truck`. Orang, sepeda, kereta, dan kelas lain diabaikan oleh filter.

---

## 16. Koneksi RTSP untuk kamera asli

Contoh perintah:

```bash
python railway_cctv.py \
  --source "rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101" \
  --preset default
```

Penyiapan di kode:

- Stream jaringan dibuka dengan `cv2.VideoCapture(src, cv2.CAP_FFMPEG)`.
- `cv2.CAP_PROP_BUFFERSIZE` diatur ke 1 untuk latency lebih rendah.
- Bila `read()` gagal, program mencoba reconnect sampai 5 kali dengan jeda 1 detik.

Yang perlu disiapkan saat produksi:

- Alamat RTSP, username, dan password kamera.
- Preset zona yang sesuai dengan sudut kamera asli di tiang 7 m.
- Resolusi dan FPS stream. Frame 2688 x 1520 otomatis diperkecil ke `--width 1280`.
- Cahaya malam atau infrared akan memengaruhi akurasi deteksi.

Koordinat zona dari video uji tidak bisa langsung dipakai untuk kamera asli bila
sudut pandangnya berbeda. Sesuaikan `ZONE_PRESETS` setelah melihat frame kamera.

---

## 17. Performa dan akurasi

- Resolusi 2688 x 1520 diperkecil ke lebar 1280 sebelum inference agar FPS wajar di CPU.
- Koordinat zona ternormalisasi jadi tidak terpengaruh resize.
- Video kecil seperti 400 x 226 tidak diperbesar agar tidak membuang waktu.
- `yolov8n` paling ringan. `yolov8s` atau `yolov8m` lebih akurat tetapi lebih lambat.
- Objek kecil atau jauh bisa terlewat. Coba `--imgsz 1280`, `--width 1920`, atau turunkan `--conf`.
- Deteksi masih per frame, tanpa tracking ID, sehingga belum ada penghitungan unik kendaraan atau kecepatan.
- Mesin pengembangan tidak memakai GPU; `torch.cuda.is_available()` bernilai `False`.

Contoh peningkatan akurasi:

```bash
python railway_cctv.py --source videos/yt_6I_EFT5iWSI.mp4 --width 1920 --imgsz 1280 --conf 0.25
```

Contoh peningkatan FPS:

```bash
python railway_cctv.py --source videos/yt_RDVK6hu3zsU.mp4 --width 960 --imgsz 640
```

---

## 18. Status pengujian

Yang sudah dilakukan dan lolos:

- Dependensi terpasang di `.venv`: OpenCV 5.0, Ultralytics 8.4, PyTorch 2.15, NumPy 2.5.
- `yolov8n.pt` berhasil diunduh dan dimuat.
- Keempat video YouTube terunduh lengkap dan bisa dibaca OpenCV.
- Video AV1 nomor 1 sudah dikonversi ke H.264.
- Preset otomatis terbukti benar untuk keempat video.
- Uji 60 frame per video: deteksi, zona, bbox, dan ALERT tampil.
- Contoh hasil tersimpan di `videos/hasil/`.
- Uji 250 frame pada video Wikimedia: 250 frame diproses, 200 frame berstatus ALERT.
- Video keluaran divalidasi: jumlah frame, resolusi, FPS, dan keberadaan piksel kuning/merah/hijau.
- Fungsi `bottom_center`, `point_in_polygon`, dan konversi koordinat diuji manual.
- `--list-presets` dan `--help` berjalan normal.
- `zones.json` berisi empat entri template untuk video uji.
- Helper `zones.json` diuji: load, pilih per `--camera`, auto-match `source_match`,
  save, normalisasi titik, dan `ZoneCollector`.
- Opsi `--calibrate`, `--camera`, `--zones`, dan `--frame-index` muncul di `--help`.
- Uji deteksi dengan `zones.json` auto-match `CAM4`: 575 frame diproses, 63 frame
  ber-ALERT, video hasil valid 400 x 226.
- `rail_seg.yaml`, `train_rail_seg.py`, `tools/prepare_frames.py`, dan
  `dataset/README.md` sudah dibuat.
- Helper auto-suggest diuji dengan model tiruan: mapping nama kelas, mask ke
  polygon, simplify, seed `ZoneCollector`, dan preview.
- PyYAML 6.0.3 terpasang. `rail_seg.yaml` lolos uji parse dan `pip check` bersih.
- `tools/prepare_frames.py` diuji menghasilkan 3 frame dari video uji.
- `--help` untuk program utama, training, dan ekstrak frame berjalan normal.
- `--auto-zones` memberi error jelas bila `rail_seg.pt` belum ada.
- `train_rail_seg.py` punya preflight dataset dan error jelas bila gambar belum ada.
- Path bobot training diperbaiki ke `runs/segment/<nama>/weights/best.pt`.
- Bug path YAML diperbaiki: `normalized_data_file()` menulis `path` absolut karena
  Ultralytics membaca `path` relatif terhadap CWD, bukan terhadap file YAML.
- Uji training end-to-end sukses dengan 30 frame berlabel dari preset
  `motor_palang`: 24 train, 6 val, 20 epoch, batch 2, imgsz 320.
  Hasil: segment mAP50 0.9714, `track_area` 0.9480, `approach_area` 0.9950.
  Bobot: `/tmp/opencode/rail_seg_runs/test/weights/best.pt`.
- Auto-suggest diuji dengan bobot nyata tersebut pada frame video uji.
  Default `--seg-conf 0.50` dan `--seg-imgsz 640` hanya menghasilkan satu kelas.
  Fallback otomatis ke conf 0.10 lalu imgsz 320 menghasilkan Zona A 4 titik dan
  Zona B 4 titik. Tanpa fallback, model uji 20 epoch perlu `--seg-conf 0.10`.
- Alur `calibrate_zones()` penuh disimulasi headless dengan `cv2` dimonkeypatch:
  model nyata, default conf/imgsz -> fallback -> polygon -> seed -> `S` ->
  `zones.json` -> load -> pilih kamera -> auto-match `source_match`. Semua lolos.
- Build paket desktop Electron 1.4.4 untuk Linux (AppImage & DEB) dan Windows (NSIS `.exe`).
- Smoke test AppImage & DEB di Linux: backend Uvicorn spawn otomatis pada port loopback acak, endpoint `/api/health` responsif, stream `/video_feed` menyajikan frame 960x540 dengan deteksi AI aktif, shutdown bersih mematikan child process Python.

Yang belum dilakukan:

- Dataset berlabel manusia belum dibuat. Label uji berasal dari preset, bukan ground truth manusia.
- `rail_seg.pt` produksi belum dilatih dari dataset berlabel manusia.
- Memproses seluruh durasi keempat video sekaligus di mesin ini.
- Verifikasi visual jendela `cv2.imshow` karena lingkungan pengembangan headless.
- Verifikasi klik mouse pada mode `--calibrate`; perlu dijalankan di komputer dengan display.
- Uji langsung dengan RTSP kamera asli dan beberapa ID kamera sekaligus.
- Penghitungan kecepatan dan tracking ID.
- Rekap jumlah kendaraan per jenis di HUD.
- Verifikasi jalannya installer Windows `RailwayCrossingAI-Setup-1.4.4.exe` pada perangkat keras / OS Windows fisik secara langsung (uji di Linux via Wine terkendala DLL `ucrtbase.dll.crealf` yang belum diimplementasikan di Wine 10).

Contoh hasil uji 60 frame:

| Video | Preset | Frame diproses | Frame dengan ALERT |
|---|---|---|---|
| `6I_EFT5iWSI.mp4` | `shorts` | 60 | 20 |
| `Z3pCcfNjZu0.mp4` | `hunting` | 60 | 60 |
| `RDVK6hu3zsU.mp4` | `pramuka` | 60 | 60 |
| `QZviAqaiXAM.mp4` | `motor_palang` | 60 | 60 |

ALERT sering muncul pada video yang ramai karena setiap frame memiliki minimal
satu kendaraan di Zona B. Ini wajar dan bisa diatur dengan mempersempit Zona B
atau menaikkan `--conf`.

---

## 19. Troubleshooting

**`Gagal membuka sumber video`**
Periksa path file, index kamera, atau kredensial RTSP. Untuk RTSP, pastikan
kamera dan komputer satu jaringan dan port 554 terbuka.

**`Your platform doesn't support hardware accelerated AV1 decoding` atau frame kosong**
Video memakai codec AV1/VP9. Konversi ke H.264 memakai `imageio-ffmpeg` seperti
pada bagian 6.1.

**FPS rendah**
Turunkan `--width`, misalnya 960. Turunkan juga `--imgsz`, misalnya 640. Pakai
`--model yolov8n.pt`.

**Kendaraan tidak terdeteksi**
Turunkan `--conf` menjadi 0.25. Naikkan `--imgsz` menjadi 1280. Pastikan objek
cukup besar dan tidak terlalu gelap.

**ALERT tidak pernah muncul**
Periksa apakah polygon merah menutupi jalur rel tempat kendaraan lewat.
Kalibrasi ulang Zona B dengan `--calibrate --camera <ID>` atau edit `zones.json`.

**ALERT muncul terus**
Zona B terlalu luas atau video sangat ramai. Persempit Zona B atau naikkan
`--conf` menjadi 0.6.

**Preset salah**
Cek nama file mengandung ID video di `SOURCE_PRESETS`. Paksa dengan
`--preset <nama>` bila perlu.

**Zona dari `zones.json` tidak dipakai**
Cek `--camera` cocok dengan ID entri. Tanpa `--camera`, `source_match` harus cocok
dengan nama file atau URL sumber. Entri JSON selalu menang atas preset.

**Kalibrasi tidak menyimpan**
Kedua zona butuh minimal tiga titik. Tekan `Enter` atau `S` hanya setelah
jumlah titik A dan B cukup. Periksa pesan `[WARN]` di terminal.

**`--auto-zones` gagal karena model tidak ada**
Latih model dulu dengan `train_rail_seg.py`. Atau pakai `--calibrate` manual.
Periksa path `--seg-model`.

**`Dataset 'rail_seg.yaml' images not found` atau tidak ada gambar**
Jalankan `tools/prepare_frames.py`. Salin frame ke `dataset/images/train` dan
`dataset/images/val`. Beri label di `dataset/labels/train` dan `dataset/labels/val`.
Training tidak bisa jalan sebelum label siap.

**Auto-suggest tidak menghasilkan zona**
Program mencoba fallback conf 0.10 lalu imgsz 320 bila satu kelas belum muncul.
Bila masih gagal, cek apakah model mengenali `track_area` dan `approach_area`.
Turunkan `--seg-conf` atau pakai `--imgsz 320`. Bila tetap gagal, pakai
`--calibrate` manual.

**Polygon auto-suggest melenceng**
Tambah label untuk sudut kamera tersebut. Gunakan `A/B`, klik, `U`, dan `R`
untuk memperbaiki titik sebelum menyimpan.

**`cv2.imshow` error di server**
Server tanpa display tidak bisa membuka jendela. Pakai `--no-show --save`.
Mode `--calibrate` juga butuh display karena memakai klik mouse.

### 19.1 Masalah instalasi dan menjalankan aplikasi

**`python: command not found` atau `'python' is not recognized`**
Di Linux pakai `python3`. Di Windows pakai `py -3.12`, atau pasang ulang Python
dari python.org dengan opsi **Add python.exe to PATH** dicentang.

**PowerShell menolak `Activate.ps1`**
Error `running scripts is disabled on this system`. Jalankan:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

**`ModuleNotFoundError: No module named 'cv2'` atau modul lain**
Virtualenv belum aktif, atau `pip` memasang paket ke Python lain. Cek:

```bash
python -c "import sys; print(sys.executable)"
```

Path yang tercetak harus menunjuk ke `.venv` di folder proyek. Kalau tidak,
aktifkan venv lalu pasang ulang `python -m pip install -r requirements.txt`.

**`libGL.so.1: cannot open shared object file` di Linux**
Paket OpenGL belum ada. Ubuntu/Debian:

```bash
sudo apt install -y libgl1 libglib2.0-0
```

Fedora: `sudo dnf install -y mesa-libGL glib2`.

**`ImportError: DLL load failed` saat import `torch` atau `cv2` di Windows**
Pasang Microsoft Visual C++ 2015-2022 Redistributable versi x64. Pastikan juga
Python 64-bit, bukan 32-bit. Campuran Python 32-bit dan wheel 64-bit selalu gagal.

**Port 8000 sudah dipakai**
Linux:

```bash
ss -ltnp | grep 8000
```

Windows:

```powershell
netstat -ano | findstr :8000
```

Hentikan proses pemakai port, atau jalankan server di port lain:

```bash
PORT=8001 python main.py
```

```powershell
$env:PORT = "8001"; python main.py
```

**Monitoring kosong atau `Gagal membuka sumber video`**
Video default tidak ikut Git. Salin video uji dari `cctv-app/videos/`, lalu pakai
`SOURCE=videos/uji_perlintasan.webm`. Bisa juga isi kolom **Tembak IP**.

**Status hardware `Terputus` padahal Arduino tercolok**
Periksa tiga hal: `settings.json` masih menunjuk `/dev/ttyUSB0`, port COM yang
benar di Windows, dan mode masih `nyata`. Buka **System Settings**, pilih port yang
terdeteksi, lalu simpan. Di Linux pastikan user ada di grup `dialout`. Di Windows
pastikan driver CH340/CP2102 terpasang.

**COM port tidak muncul di Windows**
Buka Device Manager, lihat bagian **Ports (COM & LPT)**. Kalau ada perangkat
bertanda kuning, pasang driver sesuai chip di board Arduino. Lepas lalu colok
ulang kabel USB.

**Instalasi `pip` berhenti atau sangat lambat**
PyTorch berukuran ratusan MB. Ulangi perintah yang sama, unduhan yang sudah selesai
biasanya dipakai dari cache. Di jaringan kantor dengan proxy, atur `HTTP_PROXY` dan
`HTTPS_PROXY` sebelum `pip install`.

**Folder proyek di OneDrive dan muncul error path**
Pindahkan repo ke path pendek tanpa sinkronisasi, misalnya `C:\cctv-railway` atau
`$HOME/railway`. OneDrive bisa mengunci file database dan memperlambat akses model.

**Start pertama terasa sangat lambat**
Import PyTorch dan pemuatan model butuh 10 sampai 30 detik di CPU. Ini normal.
Antivirus juga memindai file `.pyd` dan `.dll` saat pertama kali. Tambahkan folder
proyek ke exclusion antivirus bila perlu.

**Aplikasi dijalankan dari WSL tetapi Arduino tidak terdeteksi**
USB dan COM port Windows tidak otomatis terlihat di WSL. Untuk hardware Arduino,
jalankan aplikasi langsung di Windows, bukan di WSL.

---

## 20. Tanya-jawab siap pakai untuk senior

**T: Program ini bisa mengklasifikasikan jenis kendaraan?**
J: Ya. Setiap kendaraan diberi label `car`, `motorcycle`, `bus`, atau `truck`
beserta confidence. Klasifikasi berasal dari model YOLO yang sama dengan deteksi.
Belum membedakan subjenis, merek, warna, plat, atau arah gerak.

**T: Kenapa MPV besar kadang terbaca `car`, bukan `bus`?**
J: Model bawaan dilatih secara supervised pada dataset COCO. COCO tidak punya
kelas MPV, sehingga MPV besar bisa masuk `car` atau `bus`. Ini wajar. Agar lebih
spesifik, perlu fine-tuning pakai data berlabel, model lebih besar, atau arsitektur
lain seperti DETR/Faster R-CNN. Semua tetap supervised learning. Untuk kebutuhan
sekarang, fokusnya kendaraan besar di zona kritis, jadi ini bukan penghalang utama.

**T: Bisa nggak YOLO otomatis deteksi rel lalu buat zona merah dan kuning?**
J: Bisa, tapi bukan dengan `yolov8n.pt` bawaan. COCO tidak punya kelas rel.
Program ini memakai `yolov8n-seg.pt` yang dilatih untuk `track_area` dan
`approach_area`. Hasil segmentasi diubah menjadi polygon. Polygon tetap perlu
disetujui sebelum disimpan ke `zones.json`.

**T: Angka 0.75 di label kendaraan artinya apa?**
J: Itu confidence score YOLO, kira-kira keyakinan model bahwa objek di kotak itu
adalah kelas yang tertulis. Bukan akurasi sistem dan bukan jaminan mutlak benar.
Ambangnya diatur lewat `--conf`, default 0.35.

**T: Skor 0.75 itu rendah?**
J: Tidak. Untuk CCTV, 0.75 tergolong sedang–baik. Di bawah 0.5 mulai banyak
false detection, di atas 0.9 objek kecil bisa terlewat. Untuk demo default 0.35
sudah cukup; untuk alarm lebih ketat gunakan 0.6.

**T: YOLO bisa mendeteksi kecepatan mobil?**
J: Tidak. YOLO hanya deteksi dan klasifikasi per frame. Kecepatan bisa dihitung
terpisah dengan tracking ID, selisih posisi antar-frame, dan kalibrasi kamera.

**T: Program ini sudah mengirim warning ke masinis?**
J: Belum. Program baru menampilkan ALERT visual di layar dan video hasil.
Pengiriman sinyal atau notifikasi ke masinis memerlukan integrasi tambahan.

**T: Ada algoritma atau model untuk deteksi kecepatan?**
J: Ada pendekatan YOLO + tracker + homography kalibrasi kamera. Ada juga optical
flow dan model deep learning estimasi kecepatan. Radar/Lidar Doppler mengukur
kecepatan langsung, tetapi bukan solusi kamera.

**T: YOLO itu model atau algoritma?**
J: YOLO adalah arsitektur/algoritma deteksi objek. `yolov8n.pt` adalah model
hasil latih dari arsitektur YOLOv8 yang dipakai program ini. Ultralytics adalah
library-nya.

**T: Objek apa saja yang bisa dideteksi YOLO?**
J: Model bawaan COCO mengenali 80 kelas, seperti orang, mobil, motor, bus,
truk, kereta, sepeda, hewan, perabot, dan barang lain. Program ini sengaja hanya
memakai empat kelas kendaraan.

---

## 21. Pengembangan berikutnya

Ide yang bisa dikerjakan bila disetujui:

1. Tracking ID dengan ByteTrack atau DeepSORT agar kendaraan tidak dihitung berulang.
2. Estimasi kecepatan dengan kalibrasi homography dan data jarak lapangan.
3. Rekap jumlah kendaraan per jenis di HUD atau log CSV.
4. Logging kejadian masuk Zona B beserta waktu dan confidence.
5. Alarm aktif, misalnya kirim notifikasi atau sinyal ke perangkat eksternal.
6. Upload event ke server atau database untuk monitoring pusat.
7. Uji malam hari dan kondisi hujan untuk mengukur penurunan akurasi.
8. Uji auto-suggest di kamera asli setelah tiang 7 m terpasang.
9. Mode headless penuh dengan penyimpanan event, bukan hanya video.
10. Pengujian seluruh durasi video dan perbandingan akurasi antar model YOLO.
11. Tambah dataset malam, hujan, dan sudut kamera baru untuk segmentasi zona.
12. Deteksi status palang bila ALERT harus bergantung pada pintu tertutup.

---

## 22. Aplikasi desktop (Linux dan Windows)

Versi 1.4.4 hadir dalam versi desktop berbasis Electron dengan CPython portabel yang terpaket mandiri. Semua artefak rilis disimpan di folder `cctv-app/release/` dan disalin ke `railway-app/`.

### 22.1 Windows 10 / 11 64-bit — installer satu file

File yang didistribusikan:

```text
RailwayCrossingAI-Setup-1.4.4.exe
```

Cara pakai:

1. Unduh `RailwayCrossingAI-Setup-1.4.4.exe`.
2. Klik dua kali file installer. Instalasi bersifat per-user (tidak membutuhkan hak akses administrator).
3. Ikuti langkah pada wizard. Tidak butuh instalasi Python, pip, atau Node di laptop tujuan.
4. Selesai, shortcut `Railway Crossing AI` akan muncul di Start Menu dan Desktop.
5. Jalankan aplikasi dari shortcut. Splash screen akan muncul sejenak saat backend Python siap, lalu jendela utama aplikasi Electron terbuka secara otomatis (tanpa perlu membuka browser web).

Catatan:

- Butuh Windows 10 versi 1809 ke atas atau Windows 11, 64-bit. Tidak ada versi 32-bit karena PyTorch tidak mendukung wheel 32-bit.
- Runtime Visual C++ 2015-2022 Redistributable (DLL `msvcp140.dll`, `vcruntime140.dll`, dll.) sudah dibundel langsung di dalam runtime aplikasi, sehingga pengguna tidak perlu melakukan install VC++ Redistributable secara manual.
- Data operasional (database, zona, log) disimpan terpisah dari aplikasi di `%APPDATA%\RailwayCrossingAI`.
- Antivirus mungkin memindai file runtime saat pertama kali dijalankan. Ini normal dan bukan kegagalan instalasi.

### 22.2 Linux — AppImage dan .deb

File yang didistribusikan:

```text
RailwayCrossingAI-1.4.4-x86_64.AppImage
RailwayCrossingAI-1.4.4-amd64.deb
```

Cara pakai:

**Ubuntu / Debian (AppImage):**

```bash
chmod +x RailwayCrossingAI-1.4.4-x86_64.AppImage
./RailwayCrossingAI-1.4.4-x86_64.AppImage
```

AppImage membutuhkan FUSE. Pada Ubuntu 22.04 ke atas:

```bash
sudo apt install -y libfuse2
```

**Ubuntu / Debian (deb):**

```bash
sudo dpkg -i RailwayCrossingAI-1.4.4-amd64.deb
railway-crossing-ai
```

**Arch / Fedora:** Klik kanan AppImage -> Run / Allow executing as program.

Catatan:

- Data operasional disimpan di `~/.local/share/railway-crossing-ai`.
- Akses perangkat keras serial Arduino membutuhkan user terdaftar dalam grup `dialout` (`sudo usermod -aG dialout $USER`).
- AppImage membutuhkan user namespace yang aktif. Jika sandbox Chromium bermasalah di lingkungan terbatas, gunakan opsi `--no-sandbox`.

### 22.3 Kenapa aplikasi desktop tetap sama perilakunya

Desktop app adalah wrapper Electron shell + Python portabel terpaket. Backend FastAPI, deteksi YOLO, logika zona, database SQLite (`railway.db`), dan koneksi serial Arduino dijalankan oleh kode Python yang sama persis dengan versi web. Semua konfigurasi (`zones.json`, `settings.json`, `camera_source.json`) dan riwayat event akan tersimpan di folder data operasional pengguna.

### 22.4 Cara membangun paket desktop dari source code

Untuk membangun installer Windows `.exe` atau paket Linux (AppImage & `.deb`) sendiri dari Linux:

**Prasyarat sistem pengembang (Linux):**
- Node.js 20+ & npm 10+
- Tools build: `curl`, `tar`, `7z` (p7zip-full), `uv`
- Koneksi internet (untuk mengunduh CPython standalone & PyTorch wheels)

**Langkah build:**

1. Masuk ke folder desktop app:
   ```bash
   cd cctv-app
   npm install
   ```

2. Buat runtime Python portabel mandiri:
   ```bash
   # Untuk build paket Linux:
   ./desktop/build_runtime_linux.sh

   # Untuk build paket Windows (di-cross-build dari Linux tanpa Wine):
   ./desktop/build_runtime_windows.sh
   ```

3. Jalankan pemaketan dengan Electron Builder:
   ```bash
   # Build paket Linux (AppImage + DEB):
   npm run dist:linux

   # Build installer Windows NSIS (.exe):
   npm run dist:win

   # Build keduanya sekaligus:
   npm run dist
   ```

Artefak hasil build akan tersedia di folder `cctv-app/release/`.

### 22.5 Lokasi log, data operasional, dan uninstall

**Folder data & log:**

| Platform | Folder Data Operasional | File Log Backend & Electron |
|---|---|---|
| **Windows** | `%APPDATA%\RailwayCrossingAI\` | `%APPDATA%\RailwayCrossingAI\logs\backend.log`<br>`%APPDATA%\RailwayCrossingAI\logs\electron.log` |
| **Linux** | `~/.local/share/railway-crossing-ai/` | `~/.local/share/railway-crossing-ai/logs/backend.log`<br>`~/.local/share/railway-crossing-ai/logs/electron.log` |

**Reset data / Uninstall:**
- **Windows:** Buka *Settings* -> *Apps* -> *Installed Apps*, cari **Railway Crossing AI** lalu klik *Uninstall*. Untuk menghapus seluruh database & zona, hapus folder `%APPDATA%\RailwayCrossingAI`.
- **Linux DEB:** Jalankan `sudo dpkg -r railway-crossing-ai`. Untuk menghapus data, hapus `~/.local/share/railway-crossing-ai`.
- **Linux AppImage:** Hapus file `.AppImage` dan hapus folder `~/.local/share/railway-crossing-ai`.

### 22.6 Mengganti sumber video bawaan desktop

Secara default, aplikasi membawakan video sampel `uji_perlintasan.webm`.

1. **Mengganti saat aplikasi berjalan (tanpa build ulang):**
   - Buka halaman **Monitoring** atau **Zone Configuration** pada aplikasi desktop.
   - Ketik URL RTSP kamera asli atau path file video lokal pada kolom **Tembak IP**.
   - Klik **Tembak IP** atau tekan `Enter`. Aplikasi akan menyimpan pilihan tersebut ke `camera_source.json` di folder data operasional.

2. **Mengganti video bawaan paket sebelum build:**
   - Ganti file `cctv-app/videos/uji_perlintasan.webm` dengan file video baru pilihan Anda.
   - Jalankan ulang script `build_runtime_*.sh` dan `npm run dist:*`. Video baru akan otomatis dibundel ke dalam rilis desktop.

---

Catatan terakhir: dokumen ini dibuat berdasarkan seluruh diskusi proyek, termasuk
pertanyaan senior mengenai klasifikasi kendaraan, confidence, kecepatan, dan
pengertian YOLO. Simpan konfigurasi kamera di `zones.json`, konfigurasi preset
di `railway_cctv.py`, dan perbarui README ini bila perilaku program berubah.
