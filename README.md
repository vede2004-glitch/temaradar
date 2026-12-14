# Témaradar

Reggeli téma-brief a műsorhoz: a hirekx elmúlt 2 napjának témái + kiugró YouTube/podcast videók → Telegram.

- `radar.py` – az egész program (csak Python standard library)
- `channels.txt` – a figyelt csatornák, szabadon bővíthető
- `.github/workflows/radar.yml` – külső cronjob indítja (`repository_dispatch`, event_type: `temaradar-trigger`), kézzel is indítható (Actions → Reggeli témaradar → Run workflow)
- `reports/` – a napi riportok JSON-ban

Secrets (Settings → Secrets and variables → Actions): `YOUTUBE_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, és opcionálisan `ANTHROPIC_API_KEY` (enélkül sima rangsort küld, AI-összefoglaló nélkül).

Teszt: `python -m pytest test_radar.py`
