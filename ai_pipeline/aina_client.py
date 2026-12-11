"""Client asíncron unificat per a l'API d'AINA Hack 2026 (compatible amb OpenAI).

Tots els models comparteixen el mateix `base_url` i la mateixa `AINA_API_KEY`:
- ASR castellà: `whisper` (o `whisper-large-v3-ca` per a català) -> POST /v1/audio/transcriptions
- Traducció: `salamandra-ta-7b` -> POST /v1/chat/completions (format de prompt estricte)
- TTS català: `matxa-tts-ca` -> POST /v1/audio/speech (veus "0".."7", wav o mp3)
"""

from __future__ import annotations

from openai import AsyncOpenAI

from config import resolve_matxa_voice, settings

SALAMANDRA_LANGUAGES: dict[str, str] = {
    "ca": "Catalan",
    "es": "Spanish",
    "en": "English",
}


class AinaClient:
    """Reutilitza un únic `AsyncOpenAI` client per als tres models d'Aina."""

    def __init__(self, timeout: float = 60.0, max_retries: int = 3) -> None:
        settings.aina.validate()
        self._client = AsyncOpenAI(
            base_url=settings.aina.base_url,
            api_key=settings.aina.api_key,
            timeout=timeout,
            max_retries=max_retries,
        )

    async def close(self) -> None:
        await self._client.close()

    async def __aenter__(self) -> AinaClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def list_models(self) -> list[str]:
        """Llista tots els models disponibles a la plataforma (`GET /v1/models`)."""
        models = await self._client.models.list()
        return [m.id for m in models.data]

    async def transcribe(
        self,
        audio_bytes: bytes,
        language: str = "es",
        filename: str = "chunk.wav",
    ) -> str:
        """Transcriu un fragment d'àudio amb Whisper.

        NOTA de la guia AINA Hack: NO fer servir `response_format="verbose_json"`
        perquè retorna el text buit; el format per defecte (`json`) funciona bé.
        """
        result = await self._client.audio.transcriptions.create(
            model=settings.aina.whisper_model,
            file=(filename, audio_bytes),
            language=language,
        )
        return (result.text or "").strip()

    async def translate(
        self,
        text: str,
        source_lang: str = "es",
        target_lang: str = "ca",
        max_tokens: int = 1024,
    ) -> str:
        """Tradueix text amb `salamandra-ta-7b` respectant el format exacte de prompt."""
        cleaned = text.strip()
        if not cleaned:
            return ""

        src = SALAMANDRA_LANGUAGES[source_lang]
        dst = SALAMANDRA_LANGUAGES[target_lang]

        # Format exacte requerit per SalamandraTA (espais i salts de línia inclosos)
        prompt = f"Translate the following text from {src} into {dst}.\n{src}: {cleaned} \n{dst}: "

        response = await self._client.chat.completions.create(
            model=settings.aina.salamandra_model,
            messages=[
                {"role": "system", "content": ""},
                {"role": "user", "content": prompt},
            ],
            temperature=0.0,
            max_tokens=max_tokens,
        )
        return (response.choices[0].message.content or "").strip()

    async def synthesize(
        self,
        text_ca: str,
        accent: str | None = None,
        speed: float = 1.0,
        response_format: str | None = None,
    ) -> bytes:
        """Sintetitza text en català amb `matxa-tts-ca` (veus "0" a "7")."""
        cleaned = text_ca.strip()
        if not cleaned:
            return b""

        voice_id = resolve_matxa_voice(accent)
        audio_format = response_format or settings.aina.tts_format

        response = await self._client.audio.speech.create(
            model=settings.aina.matxa_model,
            voice=voice_id,
            input=cleaned,
            response_format=audio_format,
            speed=speed,
        )
        return response.read()
