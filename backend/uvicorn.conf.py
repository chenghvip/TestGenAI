# uvicorn config for fast restart (rebind port quickly)
import uvicorn

uvicorn.Config(
    app="app.main:app",
    host="127.0.0.1",
    port=8000,
    log_level="info",
    reload=False,
    # Allow rebinding quickly after crash/restart
    # (handled by uvicorn's built-in SO_REUSEADDR via socket options)
)
