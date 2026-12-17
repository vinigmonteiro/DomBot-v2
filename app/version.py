import os
APP_VERSION = "2.12.11"
BUILD_COMMIT = os.getenv("RENDER_GIT_COMMIT", "local")[:12]
PROCESS_ID = os.getenv("RENDER_INSTANCE_ID", "local")
