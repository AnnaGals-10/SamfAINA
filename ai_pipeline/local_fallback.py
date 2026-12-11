"""Pla B local: transcripció amb un model Whisper petit al portàtil si cau l'API."""

from __future__ import annotations

from config import settings


class LocalWhisperFallback:
    """Wrapper per a execució local (ex. `faster-whisper`) en cas d'emergència."""

    def __init__(self, model_size: str = settings.local_whisper_model) -> None:
        self.model_size = model_size
        self._model = None

    def load(self) -> None:
        """Carrega el model local sota demanda per no consumir RAM si no fa falta."""
        # TODO: Instal·lar `faster-whisper` i carregar WhisperModel(self.model_size, compute_type="int8")
        raise NotImplementedError("Cal descomentar i instal·lar `faster-whisper` per al Pla B local.")

    def transcribe(self, audio_wav: bytes, language: str = "es") -> str:
        if self._model is None:
            self.load()
        # TODO: Passar BytesIO(audio_wav) al model local i concatenar segments.
        raise NotImplementedError
