# Infra Google Cloud — Zelig

File: `setup_gcp.sh`, `deploy.sh`, `start_emulators.sh`, `stop_emulators.sh`. Spesifikasi: MASTER_PLAN.md bagian 5 (ZELIG).

## Emulator lokal

```bash
source infra/start_emulators.sh
# ... jalankan producer/Extract ...
bash infra/stop_emulators.sh
```

- Harus di-`source`, bukan dieksekusi, supaya variabel emulator masuk ke shell aktif.
- Topic emulator dibuat oleh `collect.producer` saat publisher pertama dibuat.
- Data emulator ephemeral: restart membersihkan run lokal.
- State hanya di `infra/.emulators/` dan sudah di-ignore.

## GCP setup

```bash
gcloud auth login
gcloud auth application-default login
export GCP_PROJECT='<project-id>'
export GCP_REGION='asia-southeast2'
export PUBSUB_TOPIC='events'
export BILLING_ACCOUNT='<billing-account-id>'
export ASYA_EMAIL='<asya-google-account-email>'
gcloud config set project "$GCP_PROJECT"
bash infra/setup_gcp.sh
bash infra/setup_gcp.sh   # rerun untuk tes idempotency
```

- Script membuat API (termasuk `billingbudgets.googleapis.com`), topic, Firestore Native, service account `stream-extract`, IAM, dan optional budget alert.
- Setelah create/existing check, script memverifikasi ulang nama budget dengan `gcloud billing budgets list`; kalau kosong ia mencetak peringatan agar dibuat manual di Console.
- Budget alert **bukan spending cap**; verifikasi manual di Console dan hentikan run jika biaya tidak wajar.
- Default Firestore database tidak boleh ditimpa; script berhenti jika bukan `FIRESTORE_NATIVE`.
- Cek: `gcloud pubsub topics describe events`, `gcloud firestore databases describe --database='(default)'`.

## Preflight cloud (read-only)

```bash
bash infra/preflight_cloud.sh
```

Mengecek lokal (file modul, `.venv`, hash evidence, env emulator kosong) lalu cloud read-only
(function state, topic, Firestore type, budget, runtime SA, jumlah dokumen koleksi kerja).
Tidak menulis, tidak publish, tidak menghapus. Exit 0 berarti siap menjalankan Phase 7.

## Deploy

```bash
STAGE_ONLY=1 GCP_PROJECT=stage-test bash infra/deploy.sh
```

Expected: `Staged runtime source at .../build/function`. Staging hanya berisi `common/`, `extract/`, `requirements.txt`, shim `main.py`, dan `.gcloudignore` — tanpa `data/`, `output/`, atau folder modul lain.

Deploy sungguhan:

```bash
export EXTRACT_SERVICE_ACCOUNT="stream-extract@$GCP_PROJECT.iam.gserviceaccount.com"
bash infra/deploy.sh
gcloud functions describe stream-extract --gen2 --project="$GCP_PROJECT" --region="$GCP_REGION" --format='value(state)'
```

Expected state: `ACTIVE`.

- Runtime Python 3.12, topic `events`, service account khusus, max 20 instances, 256 MB, timeout 540s, retry aktif.
- Dependensi runtime hanya dari `requirements-runtime.txt` (`google-cloud-firestore`, `functions-framework`, `numpy`) yang di-stage sebagai `build/function/requirements.txt`; `requirements.txt` penuh (pandas, scikit-learn, streamlit, plotly, pubsub) tetap untuk laptop/CI saja.
- Cek lokal setelah staging: `PYTHONPATH=build/function .venv/bin/python -c 'from main import handle; print(callable(handle))'` -> `True`.
- `--retry` aman karena Extract idempotent terhadap duplicate event.
- Deployer mungkin perlu role deployment dan Service Account User pada runtime SA; jangan fallback ke Owner/public access.
