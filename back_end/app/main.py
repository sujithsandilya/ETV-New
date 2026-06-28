"""
ETV unified API — ASR + TTS with shared auth and PostgreSQL (database: ETV).
Heavy routers (Whisper, Sarvam ASR, OmniVoice TTS) register on startup.
"""
from app.ffmpeg_setup import ensure_ffmpeg_configured

ensure_ffmpeg_configured()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from logger import setup_logging
from app.db import init_db
from api.routes.auth import router as auth_router
from api.routes.health import router as health_router
from api.routes.history import router as asr_history_router
from api.routes.users import router as users_router

setup_logging()

app = FastAPI(
    title="ETV Validator API",
    description="ASR and TTS validation studio with shared login and history",
    version="1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(asr_history_router)


def _register_heavy_routers() -> None:
    from eng_asr_api import router as english_router
    from hin_asr_api import router as hindi_router
    from tel_asr_api import router as telugu_router
    from indic_conformer_asr_api import router as indic_conformer_router
    from api.routes.tts_history import router as tts_history_router
    from api.routes.tts import router as tts_router
    from api.routes.asr_transcribe import router as asr_transcribe_router

    app.include_router(english_router)
    app.include_router(hindi_router)
    app.include_router(telugu_router)
    app.include_router(indic_conformer_router)
    app.include_router(tts_history_router)
    app.include_router(tts_router)
    app.include_router(asr_transcribe_router)


@app.on_event("startup")
def _startup_init_db() -> None:
    init_db()
    _register_heavy_routers()


@app.get("/")
async def root():
    return {
        "message": "ETV Validator API is running",
        "asr": {
            "transcribe": ["/english/transcribe", "/hindi/transcribe", "/telugu/transcribe"],
            "ground_truth": "/indicconformer/transcribe",
            "history": "/asr/history",
        },
        "tts": {
            "generate": "/tts/generate-tts",
            "correct": "/tts/correct-tts",
            "history": "/tts/history",
        },
        "auth": "/api/auth",
    }
