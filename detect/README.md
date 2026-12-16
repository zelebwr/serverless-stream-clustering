# 4 Detect — Salomo

File: `export_microclusters.py`, `offline_dbscan.py`, `test_detect.py`.
Spesifikasi: MASTER_PLAN.md bagian 5 (SALOMO).

## CLI

```bash
python detect/export_microclusters.py
# baca Firestore (microclusters + assignments) -> output/microclusters.json, output/assignments.json
# format microclusters identik dengan extract/local_run.py (MicroCluster.from_firestore(...).to_json())

python detect/offline_dbscan.py --eps 0.5 --min-samples 2 --min-weight 1 --severity-threshold 1.8
# tulis output/outliers.csv + cetak ringkasan event/outliers/precision/recall/F1/tp/fp/tn/fn
```

`export_microclusters.py` memakai penulisan atomik (temp file + `os.replace`) supaya JSON tidak
terbaca setengah jadi.

## Tiga aturan outlier (gabungan dengan `; ` jika lebih dari satu, urutan tetap)

1. `noise DBSCAN` — label DBSCAN = −1.
2. `micro-cluster kecil N=<n>` — `N <= min_weight`.
3. `severity FATAL` — `center[SEVERITY_INDEX] >= severity_threshold`.

DBSCAN dijalankan pada **center** (`LS/N`) dengan **`sample_weight = N`**, sehingga cluster kecil
tidak mudah menjadi core dan cluster besar lebih tahan. `--eps`/`--min-samples` harus > 0,
`--min-weight` >= 0.

`outliers.csv` kolomnya tepat: `event_id,ts_utc,mc_id,reason,raw,label`, baris diurutkan menurut
`event_id`. Event dipilih berdasarkan `assignments.mc_id` yang masuk peta alasan outlier.

Evaluasi membandingkan prediksi (event di cluster outlier) dengan label asli (`label != "-"`).
Jika tidak ada anomali berlabel, `labeled_anomalies=0` dan dicetak `accuracy=NOT_EVALUATED` — itu
bukan pernyataan akurasi.

## Parameter beku (hasil tuning HANYA BGL baris 1–1000)

```
eps=0.5  min_samples=2  min_weight=1  severity_threshold=1.8
tuning_source: BGL_2k.log lines 1-1000 only
holdout_used_for_tuning: false
```

Disimpan di `output/frozen-config.json`. Log lengkap 63 kombinasi ada di `output/tuning-log.txt`.
Default argparse `offline_dbscan.py` sudah sama dengan config beku ini, jadi menjalankan tanpa flag
pun tetap memakai parameter beku (dikunci oleh `test_cli_defaults_use_frozen_parameters`).
Baseline (eps 0.5, min-samples 3, min-weight 2): outliers=241, precision 0.398340, recall 1.000000,
F1 0.569733. Config terpilih: **outliers=229, TP=96, FP=133, TN=771, FN=0,
precision 0.419214, recall 1.000000, F1 0.590769**. Semua nilai eps 0.2–1.0 memberi hasil identik
pada min-samples 2/min-weight 1, jadi default eps=0.5 dipertahankan.

## Tes offline

```bash
python -m unittest detect.test_detect -v    # Ran 6 tests, OK
```

Mencakup kontrak JSON export, urutan alasan tiga aturan outlier, bukti `sample_weight = N` dan
center = `LS/N` (via monkeypatch `DBSCAN.fit_predict`), CSV + metrik event, serta kasus tanpa
label positif (header-only CSV, `accuracy=NOT_EVALUATED`).

## Pertanyaan dosen yang mungkin muncul

1. **Beda clustering online vs offline?** Online (Extract) hanya memutuskan event masuk
   micro-cluster mana dengan satu kali lewat dan penyimpanan CF; offline (Detect) memandang semua
   center sekaligus dengan DBSCAN untuk menemukan yang terisolasi.
2. **Apa arti `eps` dan `min_samples`?** Dua center dianggap tetangga jika jaraknya <= `eps`;
   `min_samples` (dengan bobot N) adalah ambang total bobot tetangga untuk menjadi core point;
   titik yang bukan core dan tidak terjangkau core menjadi noise (−1).
3. **Kenapa perlu aturan severity di samping noise?** Di BGL anomali paling banyak berlevel FATAL
   dan jenisnya sering muncul sehingga membentuk cluster besar yang tidak dianggap noise; aturan
   severity menangkapnya tanpa menunggu isolasi.
