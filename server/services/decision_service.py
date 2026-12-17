"""
DecisionService — NVIDIA Nemotron 3.5 Decision 8B integration.

Unlike generative LLMs, Nemotron 3.5 Decision 8B evaluates a `state` against
structured `questions` (`choice`, `noul`, `score`) in a single forward pass
(`output_tokens: 1`, ~18-25ms) and returns calibrated probabilities.

Used across 5 high-leverage decision points in 2nd Brain v2:
  1. classify_capture   — Instant note_type, folder (confidence-gated),
                          existing collection match, has_time_reference,
                          needs_enrichment
  2. classify_triage    — Inbox triage (folder + status + collection)
  3. route_chat         — Zero-friction auto-router (search | connections | overview)
  4. score_resurfacing  — Context-aware resurfacing + stale-errand filter
  5. rerank_search      — Intent-aware search reranking
  6. score_connections  — Pre-filter candidate pairs for Daily Discovery

Graceful degradation: if no decision API key/local URL is configured or any
HTTP/network error occurs, every method returns None so callers fall back
cleanly to BYOM LLM or local heuristics.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from services.ai_settings_service import AISettingsService, EffectiveAIConfig

# Calibrated confidence thresholds
_FOLDER_CONFIDENCE_THRESHOLD = 0.72
_TRIAGE_CONFIDENCE_THRESHOLD = 0.75
_COLLECTION_CONFIDENCE_THRESHOLD = 0.75
_TIME_REF_THRESHOLD = 0.65
_ENRICH_THRESHOLD = 0.55

_NOTE_TYPE_CRITERIA = {
    "note": "Allgemeines Wissen, Fakt, Lernnotiz, Referenz, Zitat oder Beobachtung",
    "reminder": "Termin, Aufgabe oder Erinnerung mit Handlungsabsicht oder Zeitbezug",
    "idea": "Kreative Idee, Konzept, Einfall oder Produkt-/Projekt-Vision",
    "question": "Offene Frage oder etwas das geklärt/recherchiert werden soll",
    "person": "Fakt, Vorliebe, Gespräch oder Info über Freunde, Familie oder Kontakte",
}

_FOLDER_CRITERIA = {
    "inbox": "Unklar, mehrdeutig oder braucht später manuelle Prüfung",
    "projects": "Konkretes Projekt oder Aufgabe mit Ziel/Ergebnis oder Deadline",
    "life": "Laufender Alltag, Gesundheit, Finanzen, Beruf, Haushalt, Gewohnheiten",
    "knowledge": "Wissen, Lernstoff, Artikel, Konzepte, Anleitungen, Zitate, Technik",
    "friends": "Freunde, Familie, Beziehungen, Geschenkideen, Treffen, Infos über Personen",
    "archive": "Erledigt, veraltet oder nicht mehr aktiv relevant",
}

_CONNECTION_TYPE_CRITERIA = {
    "none": "Keine echte konzeptionelle Verbindung (nur oberflächlich ähnlich oder zufällig)",
    "causal": "Notiz A hat zu Notiz B geführt oder ist deren Ursache",
    "contradictory": "Notiz A und Notiz B widersprechen sich oder zeigen Spannung",
    "complementary": "Notiz A und Notiz B ergänzen sich zu einem vollständigeren Bild",
    "sequential": "Notiz A ist Voraussetzung oder nächster Schritt für Notiz B",
    "analogical": "Gleiches Muster oder Prinzip in zwei verschiedenen Bereichen",
}


@dataclass(frozen=True)
class CaptureDecision:
    note_type: str
    note_type_confidence: float
    folder: str
    folder_confidence: float
    collection: str
    has_time_reference: bool
    time_reference_prob: float
    needs_enrichment: bool


@dataclass(frozen=True)
class TriageDecision:
    folder: str
    folder_confidence: float
    status: str
    collection: str


@dataclass(frozen=True)
class ChatRouteDecision:
    intent: str  # "search" | "connections" | "overview"
    agent: str   # "seeker" | "connector" | "librarian"
    confidence: float


@dataclass(frozen=True)
class ConnectionCandidateScore:
    note_b: dict
    connection_type: str
    relevance_score: float
    is_surprising: float


class DecisionService:
    _shared: "DecisionService | None" = None

    def __init__(self, client: Optional[httpx.AsyncClient] = None):
        self._client = client or httpx.AsyncClient(timeout=10.0)

    @classmethod
    def shared(cls) -> "DecisionService":
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    @classmethod
    def reset_shared(cls) -> None:
        cls._shared = None

    # ── Low-level Nemotron 3.5 Decision protocol ──────────────────────────────

    async def decide(
        self,
        state: str,
        questions: dict[str, dict[str, Any]],
        *,
        user_id: Optional[str] = None,
        config: Optional[EffectiveAIConfig] = None,
    ) -> Optional[dict[str, Any]]:
        """Execute a single-forward-pass decision query against Nemotron 3.5 Decision 8B.

        Returns the `answers` dict on success, or None if disabled / on failure.
        """
        cfg = config or AISettingsService.resolve(user_id)
        if not cfg.decision_enabled:
            return None

        headers = {"Content-Type": "application/json"}
        if cfg.decision_api_key:
            headers["Authorization"] = f"Bearer {cfg.decision_api_key}"

        payload = {
            "model": cfg.decision_model,
            "state": state,
            "questions": questions,
        }
        try:
            resp = await self._client.post(
                cfg.decision_api_url,
                headers=headers,
                json=payload,
            )
            if resp.status_code != 200:
                print(
                    f"DecisionService HTTP {resp.status_code} "
                    f"({cfg.decision_model}): {resp.text[:200]}"
                )
                return None
            data = resp.json()
            answers = data.get("answers")
            return answers if isinstance(answers, dict) else None
        except Exception as e:
            print(f"DecisionService call failed: {e}")
            return None

    # ── 1. Capture Classification (Single Pass ~20ms) ─────────────────────────

    async def classify_capture(
        self,
        text: str,
        *,
        existing_collections: list[str] | None = None,
        user_id: Optional[str] = None,
    ) -> Optional[CaptureDecision]:
        questions: dict[str, dict[str, Any]] = {
            "note_type": {
                "type": "choice",
                "instructions": "Was für eine Art Gedanke ist dieser Eintrag?",
                "criteria": _NOTE_TYPE_CRITERIA,
            },
            "folder": {
                "type": "choice",
                "instructions": "In welchen Lebensbereich gehört diese Notiz am besten?",
                "criteria": _FOLDER_CRITERIA,
            },
            "has_time_reference": {
                "type": "noul",
                "instructions": (
                    "Enthält der Text eine Zeitangabe, ein Datum, einen Wochentag "
                    "oder eine konkrete Erinnerungs-/Handlungsabsicht (z. B. 'heute Abend', "
                    "'morgen früh', 'Montag 14 Uhr', 'nicht vergessen')?"
                ),
            },
            "needs_enrichment": {
                "type": "noul",
                "instructions": (
                    "Ist der Text lang, unstrukturiert oder diktiert, sodass ein "
                    "bereinigter Titel oder spezifische Stichwörter hilfreich wären?"
                ),
            },
        }

        cols = [c for c in (existing_collections or []) if c][:20]
        if cols:
            col_criteria = {"none": "Passt eindeutig in keine der bestehenden Sammlungen"}
            for c in cols:
                col_criteria[c] = f"Gehört thematisch zur bestehenden Sammlung '{c}'"
            questions["collection"] = {
                "type": "choice",
                "instructions": "Passt diese Notiz eindeutig in eine bestehende Sammlung des Nutzers?",
                "criteria": col_criteria,
            }

        answers = await self.decide(
            f"Neue Notiz des Nutzers:\n{text[:4000]}",
            questions,
            user_id=user_id,
        )
        if not answers:
            return None

        nt_ans = answers.get("note_type", {})
        note_type = nt_ans.get("choice", "note")
        if note_type not in _NOTE_TYPE_CRITERIA:
            note_type = "note"
        nt_conf = float(nt_ans.get("confidence", 0.0))

        folder_ans = answers.get("folder", {})
        raw_folder = folder_ans.get("choice", "inbox")
        folder_conf = float(folder_ans.get("confidence", 0.0))
        # Confidence gate: ambiguous captures stay safely in "inbox"
        if raw_folder in _FOLDER_CRITERIA and folder_conf >= _FOLDER_CONFIDENCE_THRESHOLD:
            folder = raw_folder
        else:
            folder = "inbox"

        collection = ""
        if cols and "collection" in answers:
            col_ans = answers["collection"]
            chosen_col = col_ans.get("choice", "none")
            col_conf = float(col_ans.get("confidence", 0.0))
            if chosen_col in cols and col_conf >= _COLLECTION_CONFIDENCE_THRESHOLD:
                collection = chosen_col

        time_prob = float(answers.get("has_time_reference", {}).get("noul", 0.0))
        has_time = time_prob >= _TIME_REF_THRESHOLD or note_type == "reminder"

        enrich_prob = float(answers.get("needs_enrichment", {}).get("noul", 0.0))
        needs_enrichment = enrich_prob >= _ENRICH_THRESHOLD or len(text.strip()) > 70 or has_time

        return CaptureDecision(
            note_type=note_type,
            note_type_confidence=nt_conf,
            folder=folder,
            folder_confidence=folder_conf,
            collection=collection,
            has_time_reference=has_time,
            time_reference_prob=time_prob,
            needs_enrichment=needs_enrichment,
        )

    # ── 2. Inbox Triage (Single Pass per Note) ────────────────────────────────

    async def classify_triage(
        self,
        title: str,
        content: str,
        tags: list[str],
        *,
        existing_collections: list[str] | None = None,
        user_id: Optional[str] = None,
    ) -> Optional[TriageDecision]:
        state = (
            f"Titel: {title}\n"
            f"Tags: {', '.join(tags)}\n"
            f"Inhalt:\n{content[:3000]}"
        )
        questions: dict[str, dict[str, Any]] = {
            "folder": {
                "type": "choice",
                "instructions": "In welchen Bereich soll diese Eingangs-Notiz einsortiert werden?",
                "criteria": _FOLDER_CRITERIA,
            },
            "status": {
                "type": "choice",
                "instructions": "Welchen Verarbeitungsstatus sollte die Notiz erhalten?",
                "criteria": {
                    "processed": "Klar einsortiert und aktiv behalten",
                    "archived": "Erledigt, veraltet oder nicht mehr relevant",
                    "inbox": "Weiterhin unklar, im Eingang belassen",
                },
            },
        }
        cols = [c for c in (existing_collections or []) if c][:20]
        if cols:
            col_criteria = {"none": "Keine passende bestehende Sammlung"}
            for c in cols:
                col_criteria[c] = f"Gehört zur Sammlung '{c}'"
            questions["collection"] = {
                "type": "choice",
                "instructions": "Gehört diese Notiz in eine bestehende Sammlung?",
                "criteria": col_criteria,
            }

        answers = await self.decide(state, questions, user_id=user_id)
        if not answers:
            return None

        folder_ans = answers.get("folder", {})
        raw_folder = folder_ans.get("choice", "inbox")
        folder_conf = float(folder_ans.get("confidence", 0.0))
        if raw_folder in _FOLDER_CRITERIA and folder_conf >= _TRIAGE_CONFIDENCE_THRESHOLD:
            folder = raw_folder
        else:
            folder = "inbox"

        status_ans = answers.get("status", {})
        status = status_ans.get("choice", "processed")
        if folder == "inbox":
            status = "inbox"
        elif folder == "archive":
            status = "archived"
        elif status not in {"inbox", "processed", "archived"}:
            status = "processed"

        collection = ""
        if cols and "collection" in answers:
            col_ans = answers["collection"]
            if (
                col_ans.get("choice") in cols
                and float(col_ans.get("confidence", 0.0)) >= _COLLECTION_CONFIDENCE_THRESHOLD
            ):
                collection = col_ans["choice"]

        return TriageDecision(
            folder=folder,
            folder_confidence=folder_conf,
            status=status,
            collection=collection,
        )

    # ── 3. Zero-Friction Chat Auto-Router ─────────────────────────────────────

    async def route_chat(
        self,
        message: str,
        *,
        user_id: Optional[str] = None,
    ) -> Optional[ChatRouteDecision]:
        answers = await self.decide(
            f"Nachricht des Nutzers im Second-Brain-Chat:\n{message[:2000]}",
            {
                "intent": {
                    "type": "choice",
                    "instructions": "Welche Art Antwort erwartet der Nutzer auf diese Frage?",
                    "criteria": {
                        "search": "Konkrete Notizen, Fakten, Termine oder Infos im eigenen Wissen finden",
                        "connections": "Zusammenhänge, Muster, Widersprüche oder Verbindungen zwischen Gedanken entdecken",
                        "overview": "Überblick, Statistiken, offene Projekte, Eingang oder Zusammenfassung der letzten Tage",
                    },
                }
            },
            user_id=user_id,
        )
        if not answers:
            return None

        intent_ans = answers.get("intent", {})
        intent = intent_ans.get("choice", "search")
        if intent not in {"search", "connections", "overview"}:
            intent = "search"
        agent_map = {
            "search": "seeker",
            "connections": "connector",
            "overview": "librarian",
        }
        return ChatRouteDecision(
            intent=intent,
            agent=agent_map[intent],
            confidence=float(intent_ans.get("confidence", 0.0)),
        )

    # ── 4. Context-Aware Resurfacing ──────────────────────────────────────────

    async def rerank_resurfacing(
        self,
        recent_notes: list[dict],
        candidates: list[dict],
        *,
        limit: int = 3,
        user_id: Optional[str] = None,
    ) -> Optional[list[dict]]:
        cfg = AISettingsService.resolve(user_id)
        if not cfg.decision_enabled or not candidates:
            return None

        recent_summary = "\n".join(
            f"- {n.get('title', '')}: {(n.get('content', '') or '')[:140]}"
            for n in recent_notes[:4]
        ) or "(Keine aktuellen Notizen)"

        async def _score_one(note: dict) -> tuple[float, dict]:
            state = (
                f"Aktueller Fokus des Nutzers (letzte Gedanken):\n{recent_summary}\n\n"
                f"Ältere Kandidaten-Notiz:\n"
                f"Titel: {note.get('title', '')}\n"
                f"Inhalt: {(note.get('content', '') or '')[:400]}"
            )
            ans = await self.decide(
                state,
                {
                    "relevance": {
                        "type": "score",
                        "instructions": "Wie relevant oder inspirierend ist diese ältere Notiz gerade jetzt für den Nutzer?",
                        "criteria": ["Irrelevant", "Schwach", "Relevant", "Sehr relevant"],
                    },
                    "still_valuable": {
                        "type": "noul",
                        "instructions": (
                            "Ist diese Notiz noch zeitlos wertvoll (Idee, Wissen, Reflexion, "
                            "wichtiger Kontakt) statt einer veralteten Einmal-Erledigung/Einkaufsliste?"
                        ),
                    },
                },
                user_id=user_id,
                config=cfg,
            )
            if not ans:
                return (0.5, note)
            rel = float(ans.get("relevance", {}).get("score", 0.5))
            val = float(ans.get("still_valuable", {}).get("noul", 0.5))
            # Filter out obvious stale one-off chores
            if val < 0.35:
                return (-1.0, note)
            return (0.65 * rel + 0.35 * val, note)

        scored = await asyncio.gather(*(_score_one(c) for c in candidates[:10]))
        kept = [(s, n) for s, n in scored if s >= 0.0]
        if not kept:
            return candidates[:limit]
        kept.sort(key=lambda x: x[0], reverse=True)
        return [n for _, n in kept[:limit]]

    # ── 5. Intent-Aware Search Reranking ──────────────────────────────────────

    async def rerank_search(
        self,
        query: str,
        candidates: list[dict],
        *,
        limit: int = 20,
        user_id: Optional[str] = None,
    ) -> Optional[list[dict]]:
        cfg = AISettingsService.resolve(user_id)
        if not cfg.decision_enabled or not candidates:
            return None

        top_pool = candidates[:12]

        async def _score_one(note: dict) -> tuple[float, dict]:
            state = (
                f"Suchanfrage: {query}\n\n"
                f"Notiz:\nTitel: {note.get('title', '')}\n"
                f"Tags: {', '.join(note.get('tags', []) or [])}\n"
                f"Inhalt: {(note.get('content', '') or '')[:450]}"
            )
            ans = await self.decide(
                state,
                {
                    "match": {
                        "type": "score",
                        "instructions": "Wie gut beantwortet oder trifft diese Notiz die wahre Absicht der Suchanfrage?",
                        "criteria": ["Irrelevant", "Randthema", "Relevant", "Volltreffer"],
                    }
                },
                user_id=user_id,
                config=cfg,
            )
            base = float(note.get("score", 0.5))
            if not ans:
                return (base, note)
            dec_score = float(ans.get("match", {}).get("score", base))
            blended = 0.7 * dec_score + 0.3 * base
            return (blended, {**note, "score": round(blended, 4)})

        scored = await asyncio.gather(*(_score_one(c) for c in top_pool))
        scored.sort(key=lambda x: x[0], reverse=True)
        reranked = [n for s, n in scored if s >= 0.2]
        # Keep remaining candidates beyond top_pool if needed
        rest = candidates[12:]
        return (reranked + rest)[:limit]

    # ── 6. Daily Discovery Pair Pre-Scoring ───────────────────────────────────

    async def pick_best_connection(
        self,
        note_a: dict,
        candidates: list[dict],
        *,
        user_id: Optional[str] = None,
    ) -> Optional[ConnectionCandidateScore]:
        cfg = AISettingsService.resolve(user_id)
        if not cfg.decision_enabled or not candidates:
            return None

        a_text = (
            f"Notiz A — {note_a.get('title', '')}:\n"
            f"{(note_a.get('content', '') or '')[:400]}"
        )

        async def _eval_pair(note_b: dict) -> Optional[ConnectionCandidateScore]:
            state = (
                f"{a_text}\n\n"
                f"Notiz B — {note_b.get('title', '')}:\n"
                f"{(note_b.get('content', '') or '')[:400]}"
            )
            ans = await self.decide(
                state,
                {
                    "connection_type": {
                        "type": "choice",
                        "instructions": "Welche konzeptionelle Verbindung besteht zwischen Notiz A und Notiz B?",
                        "criteria": _CONNECTION_TYPE_CRITERIA,
                    },
                    "is_surprising": {
                        "type": "noul",
                        "instructions": (
                            "Ist die Verbindung zwischen Notiz A und Notiz B überraschend und "
                            "wertvoll (nicht nur dasselbe triviale Schlagwort)?"
                        ),
                    },
                },
                user_id=user_id,
                config=cfg,
            )
            if not ans:
                return None
            ct_ans = ans.get("connection_type", {})
            ctype = ct_ans.get("choice", "none")
            ct_conf = float(ct_ans.get("confidence", 0.0))
            surp = float(ans.get("is_surprising", {}).get("noul", 0.0))
            if ctype == "none" or ctype not in _CONNECTION_TYPE_CRITERIA:
                return None
            return ConnectionCandidateScore(
                note_b=note_b,
                connection_type=ctype,
                relevance_score=0.5 * ct_conf + 0.5 * surp,
                is_surprising=surp,
            )

        results = await asyncio.gather(*(_eval_pair(c) for c in candidates[:8]))
        valid = [r for r in results if r is not None and r.relevance_score >= 0.55]
        if not valid:
            return None
        valid.sort(key=lambda r: r.relevance_score, reverse=True)
        return valid[0]
