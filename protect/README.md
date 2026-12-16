# 2 Protect — Evan

File: `hasher.py`, `verify.py`, `test_protect.py`. Spesifikasi: MASTER_PLAN.md bagian 5 (EVAN).

## API

```python
from protect.hasher import log_evidence, log_batch

log_evidence(path) -> str                 # SHA-256 seluruh file evidence (dibaca per chunk 1 MiB)
log_batch(events, batch_start, batch_end) -> str  # SHA-256 batch JSON kanonik
```

`log_batch` memvalidasi bahwa `event_id` berurutan dari `batch_start` dan `batch_end` sama
dengan `event_id` terakhir; batch kosong ditolak. Producer memanggil `log_evidence` di awal dan
akhir run, dan `log_batch` setelah semua publish future batch ter-ack.

## Format custody (`output/custody.jsonl`, satu JSON per baris)

```json
{"seq": 1, "ts_utc": "2026-12-16T11:47:36.505Z", "type": "batch",
 "batch_start": 0, "batch_end": 99, "sha256": "…", "prev_hash": "…", "record_hash": "…"}
```

- `type`: `"evidence"` atau `"batch"`.
- `sha256` = hash **isi**: SHA-256 file evidence (record `evidence`) atau batch kanonik (record `batch`).
- `record_hash` = SHA-256 JSON kanonik **seluruh record** kecuali `record_hash` itu sendiri
  (`json.dumps(payload, sort_keys=True, ensure_ascii=False)`, UTF-8). Ini yang melindungi
  `ts_utc`, `type`, `batch_start`, `batch_end`, `sha256`, dan `prev_hash` dari perubahan.
- `prev_hash` record pertama = 64 nol (genesis); record berikutnya = `record_hash` record sebelumnya
  (bukan `sha256`), sehingga satu field diubah di baris mana pun memutus rantai di baris itu.
- Hash batch = SHA-256 dari JSON kanonik: `json.dumps(event, sort_keys=True, ensure_ascii=False)`
  satu event per baris + `\n`, UTF-8 — identik dengan `Event.to_json()`.

## CLI verifikasi

```bash
python protect/verify.py output/custody.jsonl data/BGL_2k.log
# sukses: "OK" (exit 0)
# gagal : "TAMPERED at seq N" (exit 1)
```

Yang diperiksa: urutan `seq` 0..n, field wajib lengkap, `record_hash` setiap baris dihitung ulang,
rantai `prev_hash` menunjuk `record_hash` baris sebelumnya, tipe record valid,
record pertama & terakhir `evidence`, tidak ada record `evidence` di tengah (satu file custody =
satu run), rentang batch berurutan tanpa celah, dan hash evidence aktual sama dengan hash di
record pertama dan terakhir.

## Tes offline

```bash
python -m unittest protect.test_protect -v    # Ran 6 tests, OK
```

Kasus: rantai evidence+batch valid, hash batch = SHA-256 JSON kanonik, record tengah diubah →
`TamperError(seq=1)`, field metadata (`ts_utc`) diubah → `TamperError(seq=1)`, evidence diubah →
gagal, batch kosong ditolak.

Demo tamper manual (pada salinan sementara, bukan evidence asli):

```bash
.venv/bin/python -m unittest protect.test_protect.ProtectTest.test_tampered_middle_record_fails -v
```

## Batasan (jangan diklaim berlebih)

- Ini mendeteksi perubahan isi chain dan perubahan evidence **terhadap kontrak di atas**, bukan
  ledger anti-tamper yang berjangkar eksternal. Siapa pun yang menulis ulang seluruh chain dari
  nol tetap bisa membuat chain "valid"; tidak ada signature/notarisasi.
- Verifier tidak merekonstruksi event batch; ia hanya memeriksa keterkaitan hash dan rentang
  `event_id` yang berurutan.
- Satu file custody hanya untuk satu run (record `evidence` di tengah ditolak).

## Pertanyaan dosen yang mungkin muncul

1. **Kenapa SHA-256?** Deterministik, satu arah, dan secara praktis bebas tabrakan; hash 256 bit
   membuat perubahan satu bit pun mengubah seluruh nilai sehingga mudah dideteksi.
2. **Kenapa ada `prev_hash`?** Supaya perubahan/penghapusan satu record merusak semua record
   setelahnya; verifier menolak di `seq` pertama yang tidak cocok. `prev_hash` menunjuk
   `record_hash` (hash seluruh baris), bukan hanya `sha256` isi batch, sehingga mengubah `ts_utc`
   atau rentang batch pun terdeteksi.
3. **Apa buktinya evidence tidak berubah?** Hash file di record `evidence` pertama dan terakhir
   harus sama dengan SHA-256 file sekarang; kalau berbeda, verifier mencetak `TAMPERED at seq N`.
