from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.adapters.registry import AdapterRegistry
from app.config import get_settings
from app.schemas import ScanRequest, ScanResponse
from app.services.scan import ScanService

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    client = httpx.AsyncClient(
        timeout=settings.request_timeout_seconds,
        headers={"User-Agent": settings.request_user_agent},
        follow_redirects=True,
    )
    registry = AdapterRegistry(settings, client)
    app.state.settings = settings
    app.state.client = client
    app.state.registry = registry
    app.state.scan_service = ScanService(registry, settings)
    try:
        yield
    finally:
        app.state.scan_service.close()
        await client.aclose()


app = FastAPI(title="Steam Arb Monitor", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return TEMPLATES.TemplateResponse(
        request,
        "index.html",
        {
            "title": "Steam / CS2 Market Spread Scanner",
        },
    )


@app.get("/api/markets")
async def list_markets(request: Request):
    registry: AdapterRegistry = request.app.state.registry
    return registry.list_market_info()


@app.post("/api/scan", response_model=ScanResponse)
async def scan(request: Request, payload: ScanRequest):
    service: ScanService = request.app.state.scan_service
    return await service.scan(payload)
