import os
APP_VERSION = "2.9.9"
BUILD_COMMIT = os.getenv("RENDER_GIT_COMMIT", "local")[:12]
PROCESS_ID = os.getenv("RENDER_INSTANCE_ID", "local")
