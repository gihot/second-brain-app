# Second Brain v2

Persönliches zweites Gehirn mit Spracheingabe, automatischer Einordnung via **NVIDIA Nemotron 3.5 Decision 8B**, **Hybrid-BYOM** Text-KI (Bonsai / OpenRouter / Ollama / beliebiges OpenAI-kompatibles Modell) und semantischer Suche.

Flutter-App (**iOS nativ** + Web + Desktop, Glass-/Wallpaper-Design) + FastAPI-Backend auf SQLite (`NoteStore` mit FTS5 & Embeddings — bereit für Railway & Multi-User).

---

## Architektur

```
Flutter App (iOS nativ + Web + Desktop)
  ├── Einheitliche Capture-Surface (iOS SFSpeechRecognizer / Web Speech)
  ├── Offline-First Hive-Cache (pro User isoliert)
  ├── Lokale iOS-Erinnerungen (flutter_local_notifications, 100 % offline & kostenlos)
  └── Hybrid-BYOM KI-Einstellungen in der App
        │
        │  REST + JWT
        ▼
FastAPI Backend (server/ — Railway-ready)
  ├── NoteStore (SQLite + FTS5 Volltext + Float32-Embeddings, strikte user_id-Isolation)
  ├── DecisionService (NVIDIA Nemotron 3.5 Decision 8B — Capture, Triage, Chat-Routing, Resurfacing, Reranking)
  └── LLMService (Hybrid-BYOM, OpenAI-kompatibel — Titel, Tags, Datumsparsing, Chat, Verknüpfungen)
```

---

## Lokal starten

### 1. Backend (`server/`)

```powershell
cd server
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`server/.env` aus `server/.env.example` anlegen (wichtigste Variablen):

```env
JWT_SECRET=<32-byte-hex>
DATA_ROOT=/tmp/second-brain-data

# Entscheidungs-KI (NVIDIA Nemotron 3.5 Decision 8B)
DECISION_API_URL=https://integrate.api.nvidia.com/v1/systemone
DECISION_API_KEY=nvapi-...
DECISION_MODEL=nvidia/nemotron-3.5-decision-8b

# Text-KI (BYOM — z. B. OpenRouter, lokales Ollama, LM Studio, Bonsai)
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=...
LLM_MODEL=qwen/qwen3-8b

# Optional: Embeddings (ohne Key automatischer Fallback auf SQLite FTS5)
EMBEDDING_API_KEY=
EMBEDDING_MODEL=text-embedding-3-small
```

Starten:

```powershell
cd server
.\.venv\Scripts\uvicorn.exe main:app --reload --env-file .env
```

### 2. Flutter-App (Web / Desktop)

```powershell
flutter pub get
flutter run -d edge --web-port 3000 --dart-define=API_BASE_URL=http://localhost:8000
```

---

## iPhone-App bauen & installieren (ohne Mac via AltStore / SideStore)

1. Im GitHub-Repository optional unter **Settings → Variables → Actions** `API_BASE_URL` auf deine Railway-URL setzen.
2. Unter **Actions → `Build iOS IPA (AltStore / SideStore)`** auf **Run workflow** klicken (oder einen Git-Tag `v2.0.0` pushen).
3. Das fertige Artifact **`SecondBrain-iOS-IPA`** (`SecondBrain.ipa`) herunterladen und direkt in **AltStore** oder **SideStore** auf dein iPhone laden.
4. Spracheingabe (`SFSpeechRecognizer`), lokale Erinnerungen (`flutter_local_notifications`) und ZIP-Backup über das iOS Share Sheet funktionieren direkt nativ auf dem iPhone.

---

## Tests & Deutsch-Benchmark

```powershell
# Flutter
flutter analyze --no-fatal-infos
flutter test

# Backend
cd server; .\.venv\Scripts\python.exe -m pytest tests/

# Nemotron 3.5 Decision 8B auf 15 deutschen Testfällen evaluieren
cd server; .\.venv\Scripts\python.exe scripts/eval_nemotron_de.py
```
