import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import auth, connections
from .config import Settings
from .db import Base, create_database, open_sessions
from .platforms import Facebook, TikTok


class ProviderLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 2:
            method, url, *rest = record.args
            if isinstance(url, httpx.URL) and (url.host == 'graph.facebook.com'
                    or (url.path.startswith('/api/oauth/') and url.path.endswith('/callback'))):
                record.args = (method, url.copy_with(query=None), *rest)
        return True


def create_app(settings: Settings | None = None, *, transport: httpx.BaseTransport | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = create_database(settings.database_url)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        http_logger = logging.getLogger('httpx')
        log_filter = ProviderLogFilter()
        http_logger.addFilter(log_filter)
        try:
            Base.metadata.create_all(engine)
            with httpx.Client(transport=transport, timeout=12, follow_redirects=False) as http:
                application.state.providers = {'facebook': Facebook(settings, http), 'tiktok': TikTok(settings, http)}
                yield
        finally:
            http_logger.removeFilter(log_filter)
            engine.dispose()

    app = FastAPI(title='Manager Account API', lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessions = open_sessions(engine)
    app.state.cipher = Fernet(settings.token_encryption_key.get_secret_value().encode())
    app.state.login_attempts = auth.LoginAttempts()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(settings.base_url).hostname])
    app.include_router(auth.router)
    app.include_router(connections.router)

    @app.middleware('http')
    async def protect_responses(request: Request, call_next):
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError):
        return JSONResponse({'detail': 'invalid_request'}, status_code=422)

    @app.get('/health')
    def health() -> dict:
        return {'status': 'ok'}

    @app.get('/', include_in_schema=False)
    def login_page() -> FileResponse:
        return FileResponse(Path(__file__).with_name('connect.html'), headers={
            'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        })

    @app.get('/connect.js', include_in_schema=False)
    def login_page_script() -> FileResponse:
        return FileResponse(Path(__file__).with_name('connect.js'), media_type='text/javascript')

    return app
