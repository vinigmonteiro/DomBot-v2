"""Build identity exposed by operational diagnostics."""
import os

APP_VERSION = "2.6.7"
BUILD_COMMIT = os.getenv("RENDER_GIT_COMMIT", os.getenv("GIT_COMMIT", "unknown"))
INSTANCE_ID = os.getenv("RENDER_INSTANCE_ID") or os.getenv("HOSTNAME") or "local"
PROCESS_ID = f"{INSTANCE_ID}:{os.getpid()}"
