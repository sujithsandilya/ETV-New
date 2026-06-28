"""
Centralized logging for the ASR Validator API (same pattern as Git-TTS-final).
"""
import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
LOG_FILE     = os.path.join(LOG_DIR, "asr_validator.log")
TTS_LOG_FILE = os.path.join(LOG_DIR, "tts_validator.log")
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

FILE_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
CONSOLE_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class _ColorFormatter(logging.Formatter):
    COLORS = {
        logging.DEBUG: "\033[36m",
        logging.INFO: "\033[32m",
        logging.WARNING: "\033[33m",
        logging.ERROR: "\033[31m",
        logging.CRITICAL: "\033[35m",
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelno, self.RESET)
        record.levelname = f"{color}{record.levelname:<8}{self.RESET}"
        return super().format(record)


def _make_file_handler(log_file: str, level: int) -> RotatingFileHandler:
    handler = RotatingFileHandler(
        log_file,
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(FILE_FORMAT, datefmt=DATE_FORMAT))
    return handler


def _make_console_handler(level: int) -> logging.StreamHandler:
    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(_ColorFormatter(CONSOLE_FORMAT, datefmt=DATE_FORMAT))
    return handler


def setup_logging() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    level = getattr(logging, LOG_LEVEL, logging.INFO)

    # ── ASR logger → asr_validator.log ────────────────────────────────────────
    asr_logger = logging.getLogger("ASR")
    if not asr_logger.handlers:
        asr_logger.setLevel(level)
        asr_logger.addHandler(_make_file_handler(LOG_FILE, level))
        asr_logger.addHandler(_make_console_handler(level))
        asr_logger.propagate = False  # don't bubble to root logger

        asr_logger.info("=" * 60)
        asr_logger.info("ASR Validator API — logging initialised")
        asr_logger.info("  Level   : %s", LOG_LEVEL)
        asr_logger.info("  Log file: %s", LOG_FILE)
        asr_logger.info("=" * 60)

    # ── TTS logger → tts_validator.log ────────────────────────────────────────
    tts_logger = logging.getLogger("TTS")
    if not tts_logger.handlers:
        tts_logger.setLevel(level)
        tts_logger.addHandler(_make_file_handler(TTS_LOG_FILE, level))
        tts_logger.addHandler(_make_console_handler(level))
        tts_logger.propagate = False  # don't bubble to root logger

        tts_logger.info("=" * 60)
        tts_logger.info("TTS Validator API — logging initialised")
        tts_logger.info("  Level   : %s", LOG_LEVEL)
        tts_logger.info("  Log file: %s", TTS_LOG_FILE)
        tts_logger.info("=" * 60)

    # Suppress noisy third-party loggers
    for noisy in ("httpx", "httpcore", "urllib3", "multipart", "transformers"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
