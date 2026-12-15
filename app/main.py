import logging
import os


def main():
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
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
