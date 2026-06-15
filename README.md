---
title: Reset Justrunmyapp
emoji: 📊
colorFrom: indigo
colorTo: green
sdk: docker
pinned: false
---

# JustRunMyApp Reset Bot

Service ini login ke dashboard `JustRunMy.App` lalu menekan tombol `Reset Timer` memakai Playwright.

## Endpoint

- `GET /` status service
- `GET /health` health check dan hasil terakhir
- `POST /reset` trigger reset manual

Jika `RESET_API_TOKEN` diisi, panggil endpoint manual dengan header:

```bash
x-reset-token: TOKEN_ANDA
```

## Environment

Salin `.env.example` menjadi `.env`, lalu isi password yang benar.

Variabel penting:

- `JRM_APP_URL`
- `JRM_EMAIL`
- `JRM_PASSWORD`
- `RESET_API_TOKEN`
- `PORT=7860`

Scheduler internal opsional:

- `AUTO_RESET_ENABLED=true`
- `AUTO_RESET_INTERVAL_HOURS=12`

## Jalan Lokal

```bash
pip install -r requirements.txt
playwright install chromium
uvicorn app:app --host 0.0.0.0 --port 7860
```

## Build Docker

```bash
docker build -t jrm-reset-bot .
docker run --rm -p 7860:7860 --env-file .env jrm-reset-bot
```

## Deploy ke Hugging Face

Pakai Docker Space lalu set secrets/env:

- `JRM_APP_URL`
- `JRM_EMAIL`
- `JRM_PASSWORD`
- `RESET_API_TOKEN`
- `PORT=7860`

Setelah hidup, trigger manual:

```bash
curl -X POST "https://YOUR-SPACE.hf.space/reset" \
  -H "x-reset-token: TOKEN_ANDA"
```
