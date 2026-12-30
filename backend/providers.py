import os
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

import httpx
import ollama
from dotenv import load_dotenv

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "").strip()
SARVAM_STT_MODEL = os.getenv("SARVAM_STT_MODEL", "saaras:v3").strip()
DEFAULT_AI_PROVIDER = os.getenv("DEFAULT_AI_PROVIDER", "ollama").strip().lower()

# Runtime health cache updated by probes and live API calls
_RUNTIME_STATE: Dict[str, Dict[str, Any]] = {}


class ProviderError(Exception):
    """Raised when an AI provider fails or is unavailable."""

    def __init__(self, provider_id: str, message: str, status_code: Optional[int] = None, category: str = "error"):
        super().__init__(message)
        self.provider_id = provider_id
        self.status_code = status_code
        self.category = category


class BaseLLMProvider(ABC):
    provider_id: str
    display_name: str
    kind: str  # "local" | "cloud"

    @abstractmethod
    def is_configured(self) -> bool:
        pass

    @abstractmethod
    def get_model_name(self) -> str:
        pass

    @abstractmethod
    def probe(self) -> Tuple[bool, str, str]:
        """Return (available, status_label, reason)."""
        pass

    @abstractmethod
    def chat(
        self,
        messages: List[Dict[str, str]],
        json_mode: bool = False,
        max_tokens: int = 1024,
        temperature: float = 0.3,
        timeout_sec: float = 40.0,
    ) -> str:
        pass


class OllamaProvider(BaseLLMProvider):
    provider_id = "ollama"
    display_name = "Ollama (Qwen3:8b)"
    kind = "local"

    def is_configured(self) -> bool:
        return bool(OLLAMA_BASE_URL)

    def get_model_name(self) -> str:
        return OLLAMA_LLM_MODEL

    def probe(self) -> Tuple[bool, str, str]:
        try:
            client = ollama.Client(host=OLLAMA_BASE_URL)
            resp = client.list()
            models = []
            if hasattr(resp, "models"):
                models = [m.model for m in resp.models]
            elif isinstance(resp, dict) and "models" in resp:
                models = [m.get("name") or m.get("model") for m in resp["models"]]
            if any(OLLAMA_LLM_MODEL in m for m in models):
                return True, "available", f"Local model {OLLAMA_LLM_MODEL} ready"
            return False, "unavailable", f"Model {OLLAMA_LLM_MODEL} not pulled in Ollama"
        except Exception as exc:
            return False, "unavailable", f"Ollama offline: {exc}"

    def chat(
        self,
        messages: List[Dict[str, str]],
        json_mode: bool = False,
        max_tokens: int = 1024,
        temperature: float = 0.3,
        timeout_sec: float = 40.0,
    ) -> str:
        try:
            client = ollama.Client(host=OLLAMA_BASE_URL)
            total_chars = sum(len(m.get("content", "")) for m in messages)
            # Expand context dynamically so long Viva prompts never silently truncate the system prompt
            num_ctx = 4096 if total_chars <= 10500 else 8192
            kwargs: Dict[str, Any] = {
                "model": OLLAMA_LLM_MODEL,
                "messages": messages,
                "think": False,
                "keep_alive": "30m",
                "options": {
                    "num_ctx": num_ctx,
                    "num_predict": max_tokens,
                    "temperature": temperature,
                },
                "stream": False,
            }
            if json_mode:
                kwargs["format"] = "json"
            resp = client.chat(**kwargs)
            msg = resp.get("message") if isinstance(resp, dict) else getattr(resp, "message", None)
            text = msg.get("content", "") if isinstance(msg, dict) else getattr(msg, "content", "")
            return (text or "").strip()
        except Exception as exc:
            raise ProviderError(self.provider_id, f"Ollama failed: {exc}") from exc


class GeminiProvider(BaseLLMProvider):
    provider_id = "gemini"
    display_name = "Google Gemini"
    kind = "cloud"

    def is_configured(self) -> bool:
        return bool(GEMINI_API_KEY)

    def get_model_name(self) -> str:
        return GEMINI_MODEL

    def probe(self) -> Tuple[bool, str, str]:
        if not self.is_configured():
            return False, "not_configured", "GEMINI_API_KEY not set in backend/.env"
        try:
            r = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": GEMINI_API_KEY},
                timeout=8.0,
            )
            if r.status_code == 200:
                return True, "available", f"Connected ({GEMINI_MODEL})"
            if r.status_code in (401, 403):
                return False, "auth_error", f"Authentication error ({r.status_code})"
            if r.status_code == 429:
                return False, "rate_limited", "Rate limit or quota exceeded (429)"
            return False, "unavailable", f"Gemini returned HTTP {r.status_code}"
        except Exception as exc:
            return False, "unavailable", f"Network error: {exc}"

    def chat(
        self,
        messages: List[Dict[str, str]],
        json_mode: bool = False,
        max_tokens: int = 1024,
        temperature: float = 0.3,
        timeout_sec: float = 40.0,
    ) -> str:
        if not self.is_configured():
            raise ProviderError(self.provider_id, "GEMINI_API_KEY not configured", category="not_configured")

        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        contents = [
            {
                "role": "model" if m.get("role") == "assistant" else "user",
                "parts": [{"text": m["content"]}],
            }
            for m in messages
            if m.get("role") != "system"
        ]

        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max(max_tokens, 4096) if json_mode else max_tokens,
                "thinkingConfig": {"thinkingBudget": 0},
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
        try:
            r = httpx.post(
                url,
                params={"key": GEMINI_API_KEY},
                json=payload,
                timeout=httpx.Timeout(timeout_sec, connect=10.0),
            )
        except Exception as exc:
            raise ProviderError(self.provider_id, f"Gemini connection error: {exc}") from exc

        if r.status_code == 429:
            raise ProviderError(self.provider_id, "Gemini rate limit or quota exceeded (429)", 429, "rate_limited")
        if r.status_code in (401, 403):
            raise ProviderError(self.provider_id, f"Gemini auth failed ({r.status_code})", r.status_code, "auth_error")
        if r.status_code >= 400:
            raise ProviderError(self.provider_id, f"Gemini error ({r.status_code}): {r.text[:200]}", r.status_code)

        data = r.json()
        candidates = data.get("candidates", [])
        if not candidates:
            raise ProviderError(self.provider_id, "Gemini returned no candidates")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise ProviderError(self.provider_id, "Gemini returned empty text")
        return text


class OpenAICompatibleProvider(BaseLLMProvider):
    def __init__(
        self,
        provider_id: str,
        display_name: str,
        api_key: str,
        model: str,
        base_url: str,
        env_var_name: str,
    ):
        self.provider_id = provider_id
        self.display_name = display_name
        self.kind = "cloud"
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._env_var = env_var_name

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def get_model_name(self) -> str:
        return self._model

    def probe(self) -> Tuple[bool, str, str]:
        if not self.is_configured():
            return False, "not_configured", f"{self._env_var} not set in backend/.env"
        try:
            # Minimal low-cost check for OpenAI/DeepSeek reachability + billing quota
            r = httpx.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model,
                    "messages": [{"role": "user", "content": "OK"}],
                    "max_tokens": 1,
                },
                timeout=10.0,
            )
            if r.status_code == 200:
                return True, "available", f"Connected ({self._model})"
            if r.status_code == 429:
                msg = ""
                try:
                    msg = r.json().get("error", {}).get("message", "")
                except Exception:
                    pass
                return False, "rate_limited", msg or "Rate limit or insufficient API credits (429)"
            if r.status_code in (401, 403):
                return False, "auth_error", f"Invalid API key ({r.status_code})"
            if r.status_code == 402:
                return False, "rate_limited", "Payment / credits required (402)"
            return False, "unavailable", f"HTTP {r.status_code}: {r.text[:140]}"
        except Exception as exc:
            return False, "unavailable", f"Network error: {exc}"

    def chat(
        self,
        messages: List[Dict[str, str]],
        json_mode: bool = False,
        max_tokens: int = 1024,
        temperature: float = 0.3,
        timeout_sec: float = 40.0,
    ) -> str:
        if not self.is_configured():
            raise ProviderError(self.provider_id, f"{self._env_var} not configured", category="not_configured")

        payload: Dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        try:
            r = httpx.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
                timeout=httpx.Timeout(timeout_sec, connect=10.0),
            )
        except Exception as exc:
            raise ProviderError(self.provider_id, f"{self.display_name} connection error: {exc}") from exc

        if r.status_code == 429:
            msg = r.text[:180]
            try:
                msg = r.json().get("error", {}).get("message", msg)
            except Exception:
                pass
            raise ProviderError(self.provider_id, msg, 429, "rate_limited")
        if r.status_code in (401, 403):
            raise ProviderError(self.provider_id, f"{self.display_name} auth failed ({r.status_code})", r.status_code, "auth_error")
        if r.status_code == 402:
            raise ProviderError(self.provider_id, f"{self.display_name} insufficient balance (402)", 402, "rate_limited")
        if r.status_code >= 400:
            raise ProviderError(self.provider_id, f"{self.display_name} error ({r.status_code}): {r.text[:200]}", r.status_code)

        data = r.json()
        choices = data.get("choices", [])
        if not choices:
            raise ProviderError(self.provider_id, f"{self.display_name} returned no choices")
        text = choices[0].get("message", {}).get("content", "").strip()
        if not text:
            raise ProviderError(self.provider_id, f"{self.display_name} returned empty content")
        return text


# Central Registry (modular: register new providers here without touching viva.py or session.py)
_LLM_PROVIDERS: Dict[str, BaseLLMProvider] = {
    "ollama": OllamaProvider(),
    "gemini": GeminiProvider(),
    "openai": OpenAICompatibleProvider(
        provider_id="openai",
        display_name="OpenAI (ChatGPT)",
        api_key=OPENAI_API_KEY,
        model=OPENAI_MODEL,
        base_url="https://api.openai.com/v1",
        env_var_name="OPENAI_API_KEY",
    ),
    "deepseek": OpenAICompatibleProvider(
        provider_id="deepseek",
        display_name="DeepSeek",
        api_key=DEEPSEEK_API_KEY,
        model=DEEPSEEK_MODEL,
        base_url="https://api.deepseek.com",
        env_var_name="DEEPSEEK_API_KEY",
    ),
}


def _update_runtime_state(pid: str, available: bool, status: str, reason: str) -> None:
    _RUNTIME_STATE[pid] = {
        "available": available,
        "status": status,
        "reason": reason,
        "checked_at": time.time(),
    }


def get_providers_status(probe: bool = False) -> Dict[str, Any]:
    """
    Return status of all LLM providers + Sarvam STT service.
    Distinguishes: configured vs available vs unavailable vs not_configured.
    """
    providers_list = []

    for pid, provider in _LLM_PROVIDERS.items():
        configured = provider.is_configured()
        if probe or (pid == "ollama" and pid not in _RUNTIME_STATE):
            avail, status, reason = provider.probe()
            _update_runtime_state(pid, avail, status, reason)
        elif pid in _RUNTIME_STATE:
            st = _RUNTIME_STATE[pid]
            avail, status, reason = st["available"], st["status"], st["reason"]
        elif configured:
            avail, status, reason = True, "configured", f"Configured ({provider.get_model_name()})"
        else:
            avail, status, reason = False, "not_configured", "API key not set in backend/.env"

        providers_list.append({
            "id": pid,
            "name": provider.display_name,
            "model": provider.get_model_name(),
            "kind": provider.kind,
            "configured": configured,
            "available": avail,
            "status": status,
            "reason": reason,
        })

    # Sarvam STT status (kept strictly separate for speech transcription)
    sarvam_configured = bool(SARVAM_API_KEY)
    sarvam_status = {
        "id": "sarvam",
        "name": "Sarvam AI (Speech-to-Text)",
        "model": SARVAM_STT_MODEL,
        "configured": sarvam_configured,
        "available": sarvam_configured,
        "status": "available" if sarvam_configured else "not_configured",
        "supported_languages": [
            {"code": "unknown", "label": "Auto-Detect"},
            {"code": "en-IN", "label": "English"},
            {"code": "hi-IN", "label": "Hindi (हिन्दी)"},
            {"code": "kn-IN", "label": "Kannada (ಕನ್ನಡ)"},
        ],
    }

    return {
        "default_provider": DEFAULT_AI_PROVIDER if DEFAULT_AI_PROVIDER in _LLM_PROVIDERS else "ollama",
        "providers": providers_list,
        "speech": sarvam_status,
    }


def generate_completion(
    messages: List[Dict[str, str]],
    provider_id: Optional[str] = None,
    json_mode: bool = False,
    max_tokens: int = 1024,
    temperature: float = 0.3,
    allow_fallback: bool = True,
    timeout_sec: float = 40.0,
) -> Dict[str, Any]:
    """
    Centralized completion entrypoint used by Viva Mode.
    Tries the selected provider first; if it fails (rate limit, auth, offline),
    automatically falls back to the next configured available provider (ending with local Ollama).
    """
    primary_id = (provider_id or DEFAULT_AI_PROVIDER or "ollama").strip().lower()
    if primary_id not in _LLM_PROVIDERS:
        raise ValueError(f"Unknown AI provider: '{primary_id}'")

    # Build ordered attempt chain without needlessly calling extra paid providers
    attempt_order = [primary_id]
    now = time.time()
    if allow_fallback:
        for candidate in ("gemini", "ollama", "deepseek", "openai"):
            if candidate not in attempt_order:
                prov = _LLM_PROVIDERS[candidate]
                rt = _RUNTIME_STATE.get(candidate)
                # Recover cloud availability after a 60s cooldown instead of locking out forever
                stale = rt is not None and (now - rt.get("checked_at", 0)) > 60.0
                if prov.is_configured() and (rt is None or rt.get("available", True) or stale):
                    attempt_order.append(candidate)
        if "ollama" not in attempt_order:
            attempt_order.append("ollama")

    errors: List[str] = []
    fallback_from = None
    fallback_reason = None

    for idx, pid in enumerate(attempt_order):
        prov = _LLM_PROVIDERS[pid]
        if not prov.is_configured():
            continue

        try:
            text = prov.chat(
                messages=messages,
                json_mode=json_mode,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout_sec=timeout_sec,
            )
            _update_runtime_state(pid, True, "available", f"Connected ({prov.get_model_name()})")
            return {
                "text": text,
                "provider_used": pid,
                "model_used": prov.get_model_name(),
                "fallback_from": fallback_from,
                "fallback_reason": fallback_reason,
            }
        except ProviderError as exc:
            _update_runtime_state(pid, False, exc.category, str(exc))
            errors.append(f"{pid}: {exc}")
            print(f"[Provider Fallback] {pid} failed ({exc.category}): {exc}", flush=True)
            if idx == 0 and allow_fallback:
                fallback_from = pid
                fallback_reason = str(exc)
            if not allow_fallback:
                raise

    raise RuntimeError(
        "All configured AI providers failed: " + " | ".join(errors)
    )


def transcribe_audio_with_sarvam(
    audio_bytes: bytes,
    filename: str = "recording.wav",
    content_type: str = "audio/wav",
    language_code: str = "unknown",
) -> Dict[str, Any]:
    """
    Transcribe speech to text using Sarvam AI's Speech-to-Text REST API.
    Supports English (en-IN), Hindi (hi-IN), Kannada (kn-IN), or Auto-detect (unknown).
    """
    if not SARVAM_API_KEY:
        raise ProviderError("sarvam", "SARVAM_API_KEY is not configured in backend/.env", category="not_configured")

    allowed_langs = {"unknown", "en-IN", "hi-IN", "kn-IN"}
    lang = language_code if language_code in allowed_langs else "unknown"

    # Strip codec params like ";codecs=opus" because Sarvam validates exact base MIME type
    clean_mime = (content_type or "audio/wav").split(";")[0].strip().lower()
    if clean_mime not in {
        "audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/mpeg3",
        "audio/x-mpeg-3", "audio/x-mp3", "audio/ogg", "audio/flac", "audio/aac", "audio/mp4", "audio/m4a",
    }:
        clean_mime = "audio/wav"

    data_fields: Dict[str, str] = {
        "model": SARVAM_STT_MODEL,
        "language_code": lang,
    }
    if SARVAM_STT_MODEL.startswith("saaras"):
        data_fields["mode"] = "transcribe"

    try:
        r = httpx.post(
            "https://api.sarvam.ai/speech-to-text",
            headers={"api-subscription-key": SARVAM_API_KEY},
            data=data_fields,
            files={"file": (filename or "recording.wav", audio_bytes, clean_mime)},
            timeout=30.0,
        )
    except Exception as exc:
        raise ProviderError("sarvam", f"Sarvam connection error: {exc}") from exc

    if r.status_code == 429:
        raise ProviderError("sarvam", "Sarvam STT rate limit exceeded (429)", 429, "rate_limited")
    if r.status_code in (401, 403):
        raise ProviderError("sarvam", f"Sarvam API key rejected ({r.status_code})", r.status_code, "auth_error")
    if r.status_code >= 400:
        raise ProviderError("sarvam", f"Sarvam STT error ({r.status_code}): {r.text[:200]}", r.status_code)

    payload = r.json()
    return {
        "transcript": (payload.get("transcript") or "").strip(),
        "language_code": payload.get("language_code") or lang,
        "request_id": payload.get("request_id"),
        "provider": "sarvam",
        "model": SARVAM_STT_MODEL,
    }
