# Evidence (READ-ONLY, jangan diubah)

Sumber: Loghub (https://github.com/logpai/loghub)

| File | Baris | Anomali | SHA-256 |
|---|---|---|---|
| BGL_2k.log | 2000 | 143 | `2a819ea540909db682005c9cf948387a40729b5c2e9f19d430e29ce704825496` |
| Thunderbird_2k.log | 2000 | 0 | `903bbfa61c34d4803e4adcb0d726ff2eeb9a2e11971243269a2035fa6c3bbeb0` |

Format baris: `<label> <epoch_seconds> <sisa baris>`. Label `-` = normal, selain itu anomali.

Pemakaian:
- **Tuning** (Salomo cari eps/min-samples): BGL baris 1–1000 (96 anomali)
- **Gladi uji akurasi** (data yang belum pernah dipakai tuning): BGL baris 1001–2000 (47 anomali)
- **Gladi format baru**: Thunderbird_2k (tanpa anomali berlabel; tujuannya memastikan tool tidak crash di log yang berbeda)
