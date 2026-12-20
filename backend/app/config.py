from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+psycopg://resolveiq:resolveiq@localhost:5433/resolveiq"
    jwt_secret: str = Field(default="change-me-to-a-long-random-string", min_length=16)
    cors_origins: str = "http://localhost:5173"
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    seed_agent_password: str = "change-me-agent"
    seed_student_password: str = "change-me-student"

    embedding_model: str = "embeddinggemma"
    embedding_dim: int = 768

    # Integration credentials: empty string == not configured.
    llm_provider: str = "ollama"
    llm_model: str = ""
    groq_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434/v1"
    # Voice path (LiveKit AI-voice sessions) uses its own, faster model.
    realtime_llm_provider: str = "groq"
    realtime_llm_model: str = "openai/gpt-oss-120b"
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v3"
    sarvam_tts_model: str = "bulbul:v3"
    sarvam_tts_speaker: str = "shubh"
    bey_api_key: str = ""
    bey_avatar_id: str = ""
    # Beyond Presence bills per session second: a session is always ended after this long, or when the student's browser leaves.
    avatar_max_seconds: int = 600
    avatar_max_sessions: int = 2
    avatar_ready_timeout_s: int = 30
    n8n_hmac_secret: str = ""
    n8n_webhook_base: str = ""

    # --- Human voice calls (WebRTC; signalling over WebSocket; audio never touches the server) ---
    call_transport: str = "webrtc"              # "webrtc" (default) | "livekit" (the earlier LiveKit path, kept for compatibility)
    stun_urls: str = "stun:stun.l.google.com:19302"   # comma separated
    turn_urls: str = ""                         # e.g. turn:turn.example.com:3478?transport=udp,turns:turn.example.com:5349?transport=tcp
    turn_shared_secret: str = ""                # coturn `static-auth-secret`; short-lived credentials are derived from it, never sent as-is
    turn_ttl_s: int = 600
    rtc_force_relay: bool = False               # iceTransportPolicy=relay (needs TURN); useful to prove the relay path
    rtc_ring_timeout_s: int = 60
    rtc_wait_admin_timeout_s: int = 180
    rtc_connect_timeout_s: int = 45
    rtc_peer_grace_s: int = 30                  # how long a participant may be offline before the call is ended

    # --- Model router (Gemma/Ollama is always registered; every other provider is optional) ---
    # Id of the provider used when a user has not chosen one. "" = derive from LLM_PROVIDER (ollama -> gemma-local).
    default_model_id: str = ""
    allow_model_fallback: bool = True
    ollama_model: str = ""                      # falls back to LLM_MODEL (when LLM_PROVIDER=ollama) or gemma3:1b
    groq_model: str = "openai/gpt-oss-120b"
    gemini_api_key: str = ""
    gemini_flash_model: str = "gemini-2.5-flash"
    gemini_pro_model: str = "gemini-2.5-pro"
    openrouter_api_key: str = ""
    openrouter_model: str = ""
    custom_llm_base_url: str = ""               # any OpenAI-compatible /chat/completions endpoint
    custom_llm_api_key: str = ""
    custom_llm_model: str = ""

    # --- Monitoring / browser agent ---
    frontend_base_url: str = "http://localhost:5173"
    developer_mode: bool = False                # enables /dev/* (admin only); never required by the student UI
    sentry_dsn: str = ""
    otel_exporter_otlp_endpoint: str = ""
    browser_channel: str = "msedge"             # Playwright channel; "" = Playwright's bundled Chromium
    browser_headless: bool = True
    browser_session_minutes: int = 5
    # Detection thresholds (seconds / counts). All overridable via env.
    det_api_failures: int = 3                   # repeated failures of one endpoint ...
    det_api_window_s: int = 120                 # ... inside this window
    det_video_wait_s: int = 15                  # video stuck buffering
    det_submission_pending_s: int = 60          # a browser-reported pending submission is only trusted after this long
    det_quiz_stall_s: int = 15                  # a quiz that has been "submitting" this long is stalled (normal grading takes ~2 s)
    quiz_protect_s: int = 120                   # the TEMPORARY hold on a second submit while ResolveIQ repairs the first; always expires
    det_job_stuck_s: int = 90
    det_ai_unresponsive_s: int = 30
    det_notify_cooldown_s: int = 900            # do not nudge the same student about the same problem again

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        """Accept a connection string pasted straight from Neon (postgres:// or postgresql://)."""
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
