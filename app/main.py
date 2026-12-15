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

    logger = logging.getLogger("dombot")
    logger.info("Iniciando DomBot Intelligence — PAPER ONLY.")
    build().run_polling()


if __name__ == "__main__":
    main()
