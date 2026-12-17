"""
German accuracy & confidence calibration benchmark for NVIDIA Nemotron 3.5 Decision 8B.

Usage:
    cd server
    $env:DECISION_API_KEY="nvapi-..."
    .\.venv\Scripts\python.exe scripts/eval_nemotron_de.py
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from services.ai_settings_service import AISettingsService
from services.decision_service import DecisionService

CASES = [
    ("muss heute Abend noch Lisa wegen dem Geburtstag schreiben", "reminder", "friends", True),
    ("Zahnarzt Termin morgen um 14 Uhr nicht vergessen", "reminder", "life", True),
    ("GraphQL vermeidet Overfetching im Vergleich zu REST bei Mobile Apps", "note", "knowledge", False),
    ("Idee: Eine lokale Second-Brain-App mit 1-Bit-Modellen auf dem iPhone", "idea", "projects", False),
    ("Warum funktioniert Web Speech API auf iOS Safari nicht?", "question", "knowledge", False),
    ("Max trinkt seinen Kaffee immer schwarz mit Hafermilch und liebt Ramen", "person", "friends", False),
    ("Bis Freitag das Railway Deployment und GitHub Actions für iOS testen", "reminder", "projects", True),
    ("Steuererklärung Belege für 2026 im Ordner sammeln", "reminder", "life", False),
    ("Buchtipp von Anna: Deep Work von Cal Newport", "note", "knowledge", False),
    ("hmm weiß noch nicht genau was ich damit anfangen soll", "note", "inbox", False),
    ("Nächste Woche Montag um 9 Budget-Review vorbereiten", "reminder", "projects", True),
    ("Wäre es besser SQLite oder direkt Postgres mit pgvector zu nutzen?", "question", "projects", False),
    ("Mamas Geburtstag ist am 12. Oktober, sie wünscht sich ein Kochbuch", "person", "friends", False),
    ("Jeden Morgen 20 Minuten rausgehen verbessert den Schlaf spürbar", "note", "life", False),
    ("Vielleicht könnten wir Nemotron als automatischen Chat-Router nutzen", "idea", "projects", False),
]


async def main() -> None:
    cfg = AISettingsService.resolve(None)
    if not cfg.decision_enabled:
        print("ERROR: Set DECISION_API_KEY (or local DECISION_API_URL) first.")
        sys.exit(1)

    svc = DecisionService()
    print(f"Benchmarking {cfg.decision_model} @ {cfg.decision_api_url}\n")

    type_ok = 0
    folder_ok = 0
    time_ok = 0
    latencies_ms: list[float] = []

    for idx, (text, exp_type, exp_folder, exp_time) in enumerate(CASES, 1):
        t0 = time.perf_counter()
        dec = await svc.classify_capture(
            text, existing_collections=["second-brain", "urlaub-2026"]
        )
        dt_ms = (time.perf_counter() - t0) * 1000
        latencies_ms.append(dt_ms)

        if dec is None:
            print(f"[{idx:02d}] FAILED (None) — {text[:50]}")
            continue

        t_hit = dec.note_type == exp_type
        f_hit = dec.folder == exp_folder
        tm_hit = dec.has_time_reference == exp_time
        type_ok += int(t_hit)
        folder_ok += int(f_hit)
        time_ok += int(tm_hit)

        print(
            f"[{idx:02d}] {dt_ms:5.0f}ms | "
            f"type={dec.note_type:8s} ({dec.note_type_confidence:.2f}, {'OK' if t_hit else f'exp {exp_type}'}) | "
            f"folder={dec.folder:9s} ({dec.folder_confidence:.2f}, {'OK' if f_hit else f'exp {exp_folder}'}) | "
            f"time={str(dec.has_time_reference):5s} ({dec.time_reference_prob:.2f}, {'OK' if tm_hit else f'exp {exp_time}'})"
        )

    n = len(CASES)
    avg_ms = sum(latencies_ms) / max(len(latencies_ms), 1)
    print("\n" + "=" * 72)
    print(f"Type accuracy:   {type_ok}/{n} ({type_ok/n*100:.0f}%)")
    print(f"Folder accuracy: {folder_ok}/{n} ({folder_ok/n*100:.0f}%)")
    print(f"Time detection:  {time_ok}/{n} ({time_ok/n*100:.0f}%)")
    print(f"Avg latency:     {avg_ms:.0f} ms")


if __name__ == "__main__":
    asyncio.run(main())
