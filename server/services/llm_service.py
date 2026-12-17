"""
LLMService — Hybrid-BYOM OpenAI-compatible text generation service.

Replaces Anthropic/Claude lock-in completely. Works with any OpenAI-compatible
chat completions endpoint:
  - OpenRouter (Qwen, Bonsai, Llama, Gemini, Claude, GPT...)
  - NVIDIA NIM
  - Local Ollama (http://localhost:11434/v1) / LM Studio / vLLM
  - Groq / OpenAI / self-hosted Bonsai

Prompts are intentionally lean and unambiguous so 8B / 1-bit mini-models
produce reliable structured JSON for capture enrichment and crisp German/matching-
language prose for chat & connection explanations.
"""
from __future__ import annotations

import json
from typing import Optional

from openai import AsyncOpenAI

from services.ai_settings_service import AISettingsService, EffectiveAIConfig
from services.identity_service import IdentityService


class LLMService:
    _shared: "LLMService | None" = None

    @classmethod
    def shared(cls) -> "LLMService":
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    @classmethod
    def reset_shared(cls) -> None:
        cls._shared = None

    @staticmethod
    def _build_client(cfg: EffectiveAIConfig) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=cfg.llm_api_key or "local-no-key",
            base_url=cfg.llm_base_url,
            timeout=25.0,
        )

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_message: str,
        user_id: Optional[str] = None,
        max_tokens: int = 800,
        temperature: float = 0.2,
        json_mode: bool = False,
    ) -> Optional[str]:
        cfg = AISettingsService.resolve(user_id)
        if not cfg.llm_enabled:
            return None

        if user_id:
            try:
                identity = IdentityService.for_user(user_id).get()
                if identity:
                    system_prompt = f"## Nutzer-Kontext\n{identity}\n\n---\n\n{system_prompt}"
            except Exception:
                pass

        client = self._build_client(cfg)
        kwargs: dict = {
            "model": cfg.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            resp = await client.chat.completions.create(**kwargs)
            choices = getattr(resp, "choices", None) or []
            if not choices:
                return None
            return (choices[0].message.content or "").strip()
        except Exception as e:
            # Some OpenAI-compatible servers don't support response_format=json_object;
            # retry once without it before giving up.
            if json_mode:
                try:
                    kwargs.pop("response_format", None)
                    resp = await client.chat.completions.create(**kwargs)
                    choices = getattr(resp, "choices", None) or []
                    if choices:
                        return (choices[0].message.content or "").strip()
                except Exception as retry_err:
                    print(f"LLMService retry failed: {retry_err}")
                    return None
            print(f"LLMService call failed: {e}")
            return None

    # ── 1. Capture Enrichment (Free Text: Title, Specific Tags, Date Parsing) ─

    async def enrich_capture(
        self,
        text: str,
        *,
        now_local: str,
        need_full_classification: bool = False,
        need_remind_at: bool = True,
        user_id: Optional[str] = None,
    ) -> Optional[dict]:
        """Extract free-text title, 2-4 specific tags, and (if needed) local remind_at.

        When Nemotron already ran, `need_full_classification=False` keeps the
        prompt tiny & focused on free-text fields only. When Nemotron is off,
        `need_full_classification=True` asks for `folder` + `note_type` as well.
        """
        extra_fields = ""
        extra_rules = ""
        if need_full_classification:
            extra_fields = (
                '  "note_type": "note|reminder|idea|question|person",\n'
                '  "folder": "inbox|projects|life|knowledge|friends|archive",\n'
                '  "collection": "",\n'
            )
            extra_rules = (
                "- note_type: note, reminder, idea, question oder person.\n"
                "- folder: inbox (wenn unklar), projects, life, knowledge, friends oder archive.\n"
                "- collection: optionales kurzes Thema oder leer.\n"
            )

        remind_rule = (
            '- remind_at: Falls ein Termin/Erinnerungszeitpunkt gemeint ist, löse ihn relativ zu '
            f'now_local="{now_local}" als lokale naive Zeit "YYYY-MM-DDTHH:MM:SS" auf '
            '(morgens=08:00, mittags=12:00, nachmittags=15:00, abends=18:00, spät=21:00, '
            'nur Tag genannt=09:00). Sonst null.\n'
            if need_remind_at
            else "- remind_at: null.\n"
        )

        system = (
            "Du strukturierst kurze Gedanken-Notizen für ein persönliches Second Brain.\n"
            "Antworte AUSSCHLIESSLICH mit gültigem JSON ohne Erklärtext.\n"
            "Regeln:\n"
            "- Behalte exakt die Sprache des Nutzers bei (Deutsch bleibt Deutsch, nie übersetzen).\n"
            "- title: prägnanter, suchbarer Titel (max. 60 Zeichen).\n"
            "- tags: 2 bis 4 kleingeschriebene spezifische Stichwörter.\n"
            f"{remind_rule}"
            f"{extra_rules}"
            "JSON-Format:\n"
            "{\n"
            '  "title": "...",\n'
            '  "tags": ["tag1", "tag2"],\n'
            f"{extra_fields}"
            '  "remind_at": null\n'
            "}"
        )

        raw = await self.complete_text(
            system_prompt=system,
            user_message=f"now_local: {now_local}\n\nNotiz:\n{text[:3000]}",
            user_id=user_id,
            max_tokens=300,
            temperature=0.1,
            json_mode=True,
        )
        return _parse_json_dict(raw)

    # ── 2. Fallback Triage (only used if Nemotron Decision API is off) ────────

    async def fallback_triage(
        self,
        title: str,
        content: str,
        tags: list[str],
        *,
        user_id: Optional[str] = None,
    ) -> Optional[dict]:
        system = (
            "Sortiere eine Eingangs-Notiz in den passenden Bereich.\n"
            "Antworte NUR mit JSON:\n"
            '{"folder": "inbox|projects|life|knowledge|friends|archive", '
            '"status": "inbox|processed|archived"}'
        )
        raw = await self.complete_text(
            system_prompt=system,
            user_message=f"Titel: {title}\nTags: {', '.join(tags)}\nInhalt:\n{content[:2000]}",
            user_id=user_id,
            max_tokens=120,
            temperature=0.0,
            json_mode=True,
        )
        return _parse_json_dict(raw)

    # ── 3. Conversational Chat (Search / Connections / Overview) ──────────────

    async def chat(
        self,
        intent: str,
        message: str,
        *,
        context_notes: list[dict],
        status_summary: Optional[dict] = None,
        user_id: Optional[str] = None,
    ) -> Optional[str]:
        role_hint = {
            "search": (
                "Finde die relevantesten Notizen zur Frage des Nutzers und beantworte sie direkt. "
                "Nenne relevante Notiztitel in Anführungszeichen."
            ),
            "connections": (
                "Entdecke 1-2 wirklich interessante, nicht-triviale Verbindungen oder Muster "
                "zwischen den Notizen und erkläre kurz, warum sie zusammengehören."
            ),
            "overview": (
                "Gib einen klaren, ruhigen Überblick über den Stand des Wissens (offener Eingang, "
                "aktive Projekte, letzte Themen) und eine konkrete Empfehlung."
            ),
        }.get(intent, "Beantworte die Frage anhand der Notizen des Nutzers.")

        system = (
            f"Du bist der persönliche Assistent im Second Brain des Nutzers. {role_hint}\n"
            "Antworte in derselben Sprache wie der Nutzer, in klarer Prosa (maximal 3-5 Sätze). "
            "Kein JSON, keine Codeblöcke, keine langen Listen."
        )

        # Compact context so 8B/Bonsai mini-models stay sharp & fast
        compact_lines = []
        for n in context_notes[:18]:
            snippet = (n.get("content") or "").replace("\n", " ")[:180]
            tags = ", ".join(n.get("tags") or [])
            compact_lines.append(
                f"- [{n.get('folder', 'inbox')}] \"{n.get('title', 'Unbenannt')}\" "
                f"(Tags: {tags}): {snippet}"
            )
        ctx_block = "\n".join(compact_lines) if compact_lines else "(Noch keine passenden Notizen)"
        status_block = ""
        if status_summary:
            status_block = (
                f"Vault-Status: {status_summary.get('total_notes', 0)} Notizen gesamt, "
                f"{status_summary.get('inbox_count', 0)} im Eingang.\n\n"
            )

        return await self.complete_text(
            system_prompt=system,
            user_message=f"{status_block}Notizen:\n{ctx_block}\n\nFrage: {message}",
            user_id=user_id,
            max_tokens=450,
            temperature=0.3,
        )

    # ── 4. Daily Discovery Connection Explanation ─────────────────────────────

    async def explain_connection(
        self,
        note_a: dict,
        note_b: dict,
        connection_type: str,
        *,
        user_id: Optional[str] = None,
    ) -> Optional[str]:
        system = (
            "Erkläre in maximal 1-2 prägnanten Sätzen (selbe Sprache wie die Notizen), "
            "warum diese beiden Notizen inhaltlich eine wertvolle Verbindung haben. "
            "Kein JSON, kein Markdown, direkt auf den Punkt."
        )
        msg = (
            f"Verbindungstyp: {connection_type}\n\n"
            f"Notiz A: {note_a.get('title', '')}\n{(note_a.get('content') or '')[:350]}\n\n"
            f"Notiz B: {note_b.get('title', '')}\n{(note_b.get('content') or '')[:350]}"
        )
        return await self.complete_text(
            system_prompt=system,
            user_message=msg,
            user_id=user_id,
            max_tokens=160,
            temperature=0.3,
        )


def _parse_json_dict(raw: Optional[str]) -> Optional[dict]:
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        inner = lines[1:-1] if lines and lines[-1].strip() == "```" else lines[1:]
        text = "\n".join(inner).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        # Try extracting first {...} object in case a mini-model added preamble
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
        return None
