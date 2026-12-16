import logging
import os
import re


class _SecretRedactionFilter(logging.Filter):
    """Redact Telegram bot tokens from all formatted log records."""
    def filter(self, record):
        try:
            message = record.getMessage()
            token = os.getenv("TELEGRAM_BOT_TOKEN", "")
            if token:
                message = message.replace(token, "[TELEGRAM_TOKEN_REDACTED]")
            message = re.sub(r"(/bot)\d+:[A-Za-z0-9_-]+", r"\1[TELEGRAM_TOKEN_REDACTED]", message)
            record.msg = message
            record.args = ()
        except Exception:
            record.msg = "[log message redacted: formatting error]"
            record.args = ()
        return True


def main():
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    redactor = _SecretRedactionFilter()
    root_logger = logging.getLogger()
    for handler in root_logger.handlers:
        handler.addFilter(redactor)
    # HTTPX includes request URLs in INFO logs; suppress routine transport URLs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    from .bot import build
    from .version import APP_VERSION, BUILD_COMMIT, PROCESS_ID
    from .macro import GDELT_CONNECT_TIMEOUT_SECONDS, GDELT_READ_TIMEOUT_SECONDS

    logger = logging.getLogger("dombot")
    logger.info(
        "Iniciando DomBot Intelligence %s — PAPER ONLY | build=%s | processo=%s | GDELT timeout connect/read=%s/%ss",
        APP_VERSION, BUILD_COMMIT, PROCESS_ID, GDELT_CONNECT_TIMEOUT_SECONDS, GDELT_READ_TIMEOUT_SECONDS,
    )
    build().run_polling()


if __name__ == "__main__":
    main()
