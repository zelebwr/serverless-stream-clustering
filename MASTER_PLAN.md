# MASTER PLAN — Serverless Stream Clustering (Final Project Forensik Digital)

> **Cara pakai file ini:** baca sampai habis. Kalau kamu pakai AI (ChatGPT / Claude / Copilot), **paste seluruh isi file ini** ke AI, lalu tulis: *"Saya <NAMA>. Bantu saya mengerjakan bagian saya sesuai MASTER_PLAN ini."* AI wajib mengikuti aturan di bagian **8. Aturan untuk AI**.

- **Repo:** `serverless-stream-clustering` (milik Zelig, private)
- **Anggota:** Asya, Zelig, Evan, Salomo, Rama
- **Deadline:**
  - **Rabu, 16 Des 2026:** link GitHub dikumpulkan, semua modul harus sudah di-push
  - **Kamis, 17 Des 2026:** presentasi/demo

---

## 0. Kita bikin apa?

Judul (dari dosen): **Stream Clustering-Based Forensic Timeline Processing on Serverless Architectures with Cost and Elasticity Analysis**

Ringkasnya: kita membangun **tool forensik** yang:
1. Menerima event log (timeline forensik) sebagai **stream**, dikirim dengan kecepatan tertentu (events/detik).
2. Memproses event itu dengan **fungsi serverless di Google Cloud** yang otomatis bertambah instance-nya saat beban naik.
3. Mengelompokkan event secara online menjadi **micro-cluster** (CF = N, LS, SS), lalu secara offline menjalankan **DBSCAN** untuk menemukan event yang **aneh (outlier)**.
4. Menjaga integritas bukti: setiap batch di-**hash SHA-256** dan dicatat di **custody log**.
5. Menampilkan **dashboard** berisi events/detik, jumlah instance, **estimasi biaya**, daftar outlier, dan timeline UTC.

**Saat demo:** dosen memberi **log publik baru** dan memilih **burst rate** di tempat. Kita harus menunjukkan **scaling, biaya, dan outlier**.

### Output yang diharapkan
| Output | Isi |
|---|---|
| `output/custody.jsonl` | Hash SHA-256 setiap batch dan evidence (hash-chain) |
| `output/outliers.csv` | Event yang terdeteksi aneh, lengkap dengan timestamp UTC dan alasannya |
| `output/metrics.json` | Jumlah event, invocation, instance, durasi |
| Dashboard (Streamlit) | Events/detik, instance, biaya, outlier, timeline UTC |
| `report/REPORT.md` / PDF | Laporan akhir; setiap temuan disertai bukti |

### Cara dosen menilai
| Aspek | Poin | Artinya |
|---|---|---|
| Eksekusi & prosedur | 30 | Tool jalan di evidence baru; evidence tidak berubah dan di-hash |
| Akurasi | 20 | Outlier cocok dengan answer key |
| Pemahaman | 20 | **Dinilai per orang:** kamu harus bisa menjelaskan kode modulmu sendiri |
| Report | 15 | Laporan jelas, setiap temuan ada buktinya |
| Subjektif | 15 | Usaha dan kerja tim, **dilihat dari git history** (siapa commit apa) |

⚠️ **Setiap orang WAJIB commit modulnya sendiri dari akun GitHub-nya sendiri.**

---

## 1. Arsitektur

```
 data/*.log (evidence, READ-ONLY)
      │
      ▼
 [1 COLLECT · Zelig] producer.py --rate N ──────► Pub/Sub topic "events"
      │                                                  │ (trigger)
      ▼                                                  ▼
 [2 PROTECT · Evan] hasher.py                 [3 EXTRACT · Asya] Cloud Run function
  SHA-256 per batch → custody.jsonl            event → vektor fitur → update micro-cluster
                                                         │
                                                         ▼
                                               Firestore: microclusters, assignments, instances
                                                         │
                                                         ▼
                                     [4 DETECT · Salomo] DBSCAN pada center micro-cluster
                                                         │ outliers.csv + akurasi
                                                         ▼
                                     [5 REPORT · Rama] dashboard + cost.py + REPORT.md
```

| Komponen | Layanan Google Cloud | Emulator lokal (macOS) |
|---|---|---|
| Queue | Pub/Sub | `gcloud beta emulators pubsub start` |
| Fungsi serverless | Cloud Run functions (Python 3.12) | `functions-framework` |
| Penyimpanan micro-cluster | Firestore | `gcloud emulators firestore start` |
| Metrik | Cloud Monitoring | koleksi `instances` di Firestore |

---

## 2. Data latihan

Ambil dari **Loghub** (https://github.com/logpai/loghub):
- **`BGL_2k.log`** (143 anomali)
  - baris **1–1000** → untuk **tuning** (96 anomali)
  - baris **1001–2000** → untuk **gladi uji akurasi** (47 anomali, tidak boleh dipakai tuning)
- **`Thunderbird_2k.log`** (tanpa anomali berlabel) → untuk gladi **format log baru**, memastikan tool tidak crash

Keduanya memakai format yang sama di awal baris:
```
<label> <epoch_seconds> <sisa baris...>
```
- `label` = `-` artinya **normal**; selain itu artinya **anomali**. Label **hanya untuk evaluasi akurasi** dan **TIDAK BOLEH dipakai sebagai fitur**.
- `epoch_seconds` → diubah ke UTC ISO 8601.

File log disimpan di `data/` dan **tidak boleh diubah**. Buka dengan mode read-only (`open(path, "rb")` / `"r"`).

---

## 3. Kontrak data (WAJIB SAMA, jangan diubah tanpa izin Asya)

Didefinisikan di `common/schema.py` (dibuat oleh Asya).

### Event (Collect → Pub/Sub → Extract)
```json
{
  "event_id": 17,
  "ts_utc": "2005-06-03T15:42:50Z",
  "source": "BGL_2k.log",
  "line_no": 17,
  "raw": "R02-M1-N0-C:J12-U11 RAS KERNEL INFO instruction cache parity error corrected",
  "label": "-"
}
```
Dikirim ke Pub/Sub sebagai JSON (UTF-8). `event_id` unik dan berurutan mulai dari 0.

### Firestore
- Project: `avid-atlas-476411-e3`, database: **`serverless-stream-clustering-database`** (bukan `(default)`)
- Selalu buat client dengan `firestore.Client(project=GCP_PROJECT, database=FIRESTORE_DATABASE)`; dua konstanta itu ada di `common/config.py`

| Koleksi | Dokumen | Field |
|---|---|---|
| `microclusters` | `mc_<8 hex acak>` | `N` (int), `LS_0..LS_{D-1}` (float), `SS_0..SS_{D-1}` (float), `first_ts`, `last_ts` (epoch detik UTC) |
| `assignments` | `<event_id>` | `event_id`, `mc_id`, `ts_utc`, `source`, `line_no`, `raw`, `label` |
| `instances` | `<instance_id>` | `first_seen`, `last_seen` (timestamp server), `count` (jumlah event diproses), `exec_ms_total` |

- `D = 18` (16 dimensi hashing kata + severity + panjang pesan). Semua konstanta ada di `common/config.py`.
- Fitur severity ada di indeks `SEVERITY_INDEX` (= 16), nilainya `0..2` (`SEVERITY_WEIGHT` × 0/0.4/0.7/1.0).
- Untuk membaca dokumen Firestore jadi objek, pakai `MicroCluster.from_firestore(doc_id, doc_dict)` dari `extract/microcluster.py` (sudah ada `.center()` dan `.radius()`).

### File output (folder `output/`)
- `custody.jsonl` — satu JSON per baris:
  `{"seq": 0, "ts_utc": "...", "type": "evidence|batch", "batch_start": 0, "batch_end": 99, "sha256": "...", "prev_hash": "..."}`
- `microclusters.json` — list of `{"mc_id", "N", "LS": [D], "SS": [D], "center": [D], "radius", "first_ts", "last_ts"}` (input Detect)
- `assignments.json` — list of dokumen `assignments` (lihat tabel di atas)
- `outliers.csv` — kolom: `event_id,ts_utc,mc_id,reason,raw,label`
- `metrics.json` — `{"events": int, "invocations": int, "max_instances": int, "duration_s": float, "avg_exec_ms": float, "memory_mb": int, "rate": int}`

---

## 4. Struktur repo

```
serverless-stream-clustering/
├── MASTER_PLAN.md          ← file ini
├── README.md               ← cara menjalankan (Asya)
├── requirements.txt
├── common/                 ← Asya
│   ├── schema.py
│   └── config.py
├── collect/                ← Zelig
│   └── producer.py
├── infra/                  ← Zelig
│   ├── setup_gcp.sh
│   ├── deploy.sh
│   └── start_emulators.sh
├── protect/                ← Evan
│   ├── hasher.py
│   └── verify.py
├── extract/                ← Asya
│   ├── main.py             (entry point Cloud Run function)
│   ├── features.py
│   └── microcluster.py
├── detect/                 ← Salomo
│   ├── export_microclusters.py
│   └── offline_dbscan.py
├── report/                 ← Rama
│   ├── cost.py
│   ├── dashboard.py
│   └── REPORT.md
├── data/                   (log latihan, read-only)
├── output/                 (hasil run)
└── slides/                 ← Evan
```

---

## 5. Pembagian tugas

### 👤 ASYA — Modul 3 EXTRACT + Integrator + Project Lead
**File:** `common/*`, `extract/*`, `README.md`
- Membuat skeleton repo, `common/schema.py`, `common/config.py`, `requirements.txt`
- `extract/features.py`: mengubah `raw` menjadi vektor berdimensi D (hashing token dengan angka di-mask, tingkat severity, panjang pesan)
- `extract/microcluster.py`: algoritma online micro-cluster (CluStream-style): cari micro-cluster terdekat; kalau masih di dalam radius, gabung; kalau tidak, buat yang baru. Update N/LS/SS memakai **`firestore.Increment`** (atomik)
- `extract/main.py`: fungsi yang dipicu Pub/Sub, mencatat instance ID ke koleksi `instances`
- Integrasi semua modul dan memimpin gladi

**Harus bisa dijelaskan:** CF = (N, LS, SS); center = LS/N; radius = √(SS/N − (LS/N)²); kenapa update harus atomik saat banyak instance berjalan bersamaan.

---

### 👤 ZELIG — Modul 1 COLLECT + Google Cloud
**File:** `collect/producer.py`, `infra/*`
- **Google Cloud (paling lambat Rabu 12.00):**
  - Aktifkan kredit edukasi, buat project GCP
  - Aktifkan API Pub/Sub, Cloud Run functions, Firestore (Native mode), Cloud Monitoring
  - Buat topic Pub/Sub `events`
  - **Pasang budget alert $5**
  - **Invite Asya ke project GCP (role Editor)**
  - Invite Asya ✅, Evan, Salomo, Rama ke repo GitHub
- `infra/start_emulators.sh`: menjalankan emulator Pub/Sub dan Firestore di lokal
- `infra/deploy.sh`: deploy `extract/` sebagai Cloud Run function dengan trigger Pub/Sub, **`--max-instances=20`**, memory 256 MB
- `collect/producer.py`:
  ```
  python collect/producer.py data/BGL_2k.log --rate 100 [--dry-run] [--batch-size 100] [--start-line 1] [--end-line 1000]
  ```
  - `--start-line` / `--end-line`: hanya mengirim rentang baris tertentu (dipakai untuk memisahkan data tuning dan gladi)
  - Baca log **read-only**, parse `label` dan `epoch` → `ts_utc`, buat Event sesuai kontrak
  - Kirim ke Pub/Sub dengan kecepatan `--rate` events/detik
  - Setiap `--batch-size` event, panggil `protect.hasher.log_batch(...)` (modul Evan)
  - Di awal dan akhir run, panggil `protect.hasher.log_evidence(path)`
  - `--dry-run`: cetak event ke layar tanpa mengirim
  - Tulis `output/metrics.json` bagian `events`, `rate`, `duration_s`

**Harus bisa dijelaskan:** cara rate limiting bekerja, kenapa queue menyerap burst, konversi epoch ke UTC, setup GCP.

---

### 👤 EVAN — Modul 2 PROTECT + Slide presentasi
**File:** `protect/hasher.py`, `protect/verify.py`, `slides/`
- `protect/hasher.py`:
  - `log_evidence(path) -> str`: SHA-256 seluruh file evidence (dibaca per chunk), lalu append ke `output/custody.jsonl`
  - `log_batch(events: list[dict], batch_start: int, batch_end: int) -> str`: SHA-256 dari batch (JSON canonical: `sort_keys=True`, satu event per baris), lalu append ke custody
  - Setiap baris menyimpan `prev_hash` (hash baris sebelumnya) → **hash-chain**
- `protect/verify.py`:
  ```
  python protect/verify.py output/custody.jsonl data/BGL_2k.log
  ```
  - Cek hash-chain utuh dan hash evidence di awal sama dengan di akhir
  - Output `OK` atau `TAMPERED at seq X`
- Buat contoh pengujian: ubah satu baris custody → verify harus gagal
- **Slide presentasi** (paling lambat Rabu malam): 1 slide per modul, ditambah arsitektur dan hasil

**Harus bisa dijelaskan:** chain of custody, kenapa SHA-256, cara kerja hash-chain, bukti bahwa evidence tidak berubah.

---

### 👤 SALOMO — Modul 4 DETECT
**File:** `detect/export_microclusters.py`, `detect/offline_dbscan.py`
- `export_microclusters.py`: ambil semua dokumen `microclusters` dan `assignments` dari Firestore, simpan ke `output/microclusters.json` dan `output/assignments.json` **dengan format yang sama** seperti hasil `extract/local_run.py` (pakai `MicroCluster.from_firestore(...).to_json()`)
- `offline_dbscan.py`:
  ```
  python detect/offline_dbscan.py --eps 0.5 --min-samples 3
  ```
  - Hitung center = LS/N untuk setiap micro-cluster
  - Jalankan `sklearn.cluster.DBSCAN` dengan `sample_weight=N`
  - Outlier = micro-cluster yang memenuhi **salah satu**:
    1. **noise** DBSCAN (label −1)
    2. N kecil (`--min-weight`, default 2)
    3. **severity tinggi**: `center[SEVERITY_INDEX] >= 0.9 * SEVERITY_WEIGHT` (`--severity-threshold`)
  - ⚠️ Aturan 3 **penting**: di BGL semua anomali berlevel FATAL, dan jenis anomali terbanyak (TLB error, 60 baris) justru sering muncul, jadi tidak tertangkap kalau hanya pakai noise. Hasil uji coba Asya di BGL baris 1–1000: noise saja → F1 ≈ 0.15; noise + severity → **recall 1.00, precision ≈ 0.40, F1 ≈ 0.57**. Tugasmu: coba naikkan precision tanpa menurunkan recall banyak.
  - Petakan micro-cluster outlier → event lewat `assignments` → tulis `output/outliers.csv` (kolom `reason`, misalnya `"noise DBSCAN"` / `"micro-cluster kecil N=2"` / `"severity FATAL"`)
  - Hitung **precision, recall, F1** terhadap `label` (anomali = label ≠ `-`), lalu cetak hasilnya
- **Data untuk tes sudah bisa dibuat sekarang, tanpa cloud:**
  ```
  python -m extract.local_run data/BGL_2k.log --end-line 1000
  ```
  → menghasilkan `output/microclusters.json` dan `output/assignments.json`
- Cari nilai `eps` / `min-samples` terbaik **hanya di BGL baris 1–1000**, lalu catat di `report/REPORT.md`. Baris 1001–2000 disimpan untuk uji akhir saat gladi

**Harus bisa dijelaskan:** beda clustering online (micro-cluster) dan offline (DBSCAN), arti eps dan min_samples, kenapa outlier = noise, arti precision/recall.

---

### 👤 RAMA — Modul 5 REPORT + Laporan akhir
**File:** `report/cost.py`, `report/dashboard.py`, `report/REPORT.md`
- `report/cost.py`: `estimate_cost(metrics: dict) -> dict`
  - Biaya fungsi = invocations × harga per request + (durasi eksekusi × memori GB) × harga per GB-detik (dan vCPU-detik)
  - Biaya Pub/Sub = jumlah data × harga
  - **Ambil harga resmi** dari halaman pricing Google Cloud (Cloud Run functions & Pub/Sub), simpan sebagai konstanta dengan **link sumbernya** di komentar
  - Tambahkan juga "biaya per 1 juta event"
- `report/dashboard.py` (Streamlit): `streamlit run report/dashboard.py`
  - Angka utama: total event, events/detik, max instance, estimasi biaya
  - Grafik: instance aktif dari waktu ke waktu (dari koleksi `instances` / metrics)
  - Tabel outlier dari `outliers.csv`
  - Timeline UTC outlier
  - Status custody (hasil `verify.py`)
- Data micro-cluster & assignments untuk dashboard bisa dibuat sekarang: `python -m extract.local_run data/BGL_2k.log`. Untuk `outliers.csv`, `metrics.json`, dan data `instances`, pakai **file dummy** dulu sesuai kontrak di bagian 3
- Catatan dari tes burst (8 instance paralel): micro-cluster jadi **241**, padahal berurutan hanya **78**, karena tiap instance belum sempat melihat micro-cluster buatan instance lain (cache 2 detik). Precision turun 0.40 → 0.33, recall tetap 1.00. **Masukkan temuan ini ke report** sebagai bagian analisis elastisitas
- `report/REPORT.md` (paling lambat Rabu malam, final Kamis pagi): ringkasan, metodologi, hasil scaling (rate pelan vs burst), biaya, outlier beserta bukti (baris log asli + timestamp UTC + hash batch), akurasi, kesimpulan

**Harus bisa dijelaskan:** rumus biaya, cara membaca dashboard, kenapa biaya serverless naik-turun mengikuti beban.

---

## 6. Timeline

| Waktu | Asya | Zelig | Evan | Salomo | Rama |
|---|---|---|---|---|---|
| **Selasa malam** | Skeleton repo + `common/` + push MASTER_PLAN | Buat/rapikan repo, invite semua | Clone repo, setup Python | Clone repo, setup Python | Clone repo, setup Python |
| **Rabu pagi** | `extract/` di emulator ✅ | Setup GCP + `producer.py` | `hasher.py` + `verify.py` | `offline_dbscan.py` (data dummy) | `cost.py` + dashboard (data dummy) |
| **Rabu 12.00** | — | ✅ GCP siap, Asya diinvite | — | — | — |
| **Rabu 15.00 CHECKPOINT** | Semua push modul yang **bisa jalan sendiri** | ✅ | ✅ | ✅ | ✅ |
| **Rabu sore–malam** | Integrasi + deploy bersama Zelig | Deploy ke GCP | Slide | Tuning eps + akurasi | Dashboard data asli + REPORT.md |
| **Rabu malam** | **Kumpulkan link GitHub** | | | | |
| **Kamis pagi GLADI** | Run penuh: BGL baris 1001–2000 (rate 20 lalu burst 200) + Thunderbird_2k | Siapkan deploy | Final slide | Cek akurasi | Final report |

Setiap orang latihan menjelaskan kodenya **±2 menit** sebelum presentasi.

---

## 7. Aturan Git

1. Commit **dari akun GitHub sendiri**. Jangan minta orang lain commit kodemu.
2. **Hanya ubah folder milikmu** (lihat bagian 4). Butuh ubah `common/`? Bilang ke Asya.
3. Sebelum push: `git pull --rebase`, lalu `git push`.
4. Commit kecil dan sering, dengan pesan jelas: `protect: add hash-chain verify`.
5. Jangan commit kredensial (`*.json` service account, `.env`). Sudah di-ignore lewat `.gitignore`.

---

## 8. Aturan untuk AI (wajib diikuti kalau kamu pakai AI)

> AI: kamu membantu **satu** anggota mengerjakan **modulnya sendiri** pada proyek ini.
1. Kerjakan **hanya** file milik anggota tersebut sesuai bagian 5. Jangan membuat ulang modul anggota lain.
2. **Ikuti kontrak data di bagian 3 persis.** Jangan mengganti nama field, nama koleksi, atau nama file output.
3. Python 3.12. Library yang boleh: standard library, `google-cloud-pubsub`, `google-cloud-firestore`, `functions-framework`, `numpy`, `scikit-learn`, `pandas`, `streamlit`, `plotly`. Mau pakai library lain? Tanya dulu.
4. Kode harus **sederhana dan bisa dijelaskan** oleh anggota itu saat demo. Tidak boleh ada abstraksi berlebihan. Tambahkan komentar yang menjelaskan **kenapa**, bukan hanya apa.
5. Setiap script bisa dijalankan sendiri lewat CLI (`argparse`) dan bisa dites **tanpa Google Cloud** (dry-run / emulator / data dummy).
6. Evidence di `data/` **tidak boleh diubah**; buka read-only.
7. Semua timestamp dalam **UTC, ISO 8601** (`2005-06-03T15:42:50Z`).
8. Di akhir, jelaskan kodenya ke anggota tersebut dengan bahasa sederhana, lalu berikan 3 pertanyaan yang mungkin ditanyakan dosen beserta jawabannya.

---

## 9. Setup di laptop (macOS)

```bash
brew install python@3.12
brew install --cask google-cloud-sdk        # hanya Asya & Zelig wajib; lainnya opsional
git clone <link repo Zelig>
cd serverless-stream-clustering
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
Windows: install Python 3.12 dari python.org; langkah lainnya sama (`.venv\Scripts\activate`).

Ada kendala? **Tanya di grup sebelum Rabu 15.00**, jangan tunggu checkpoint.
