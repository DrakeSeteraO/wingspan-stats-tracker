import os
import sys
import time
from collections import defaultdict, deque
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import asyncio
import httpx
from fastapi import FastAPI, Request


sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv()

from pi_backend.routes.ledger import router as ledger_router
from pi_backend.routes.trend import router as trend_router
from pi_backend.routes.high_score import router as high_score_router
from pi_backend.routes.oracle import router as oracle_router

PI_API_SECRET = os.getenv("PI_API_SECRET")

# Rate-limit settings
PER_IP_LIMIT = 100      # max requests per minute per client IP
GLOBAL_LIMIT = 240      # max total requests per minute across the entire Pi
WINDOW_SECONDS = 60

ip_requests: dict[str, deque[float]] = defaultdict(deque)
global_requests: deque[float] = deque()

app = FastAPI()

_telemetry_client = httpx.AsyncClient(timeout=1.0)

async def _report_hit():
    try:
        await _telemetry_client.post(
            "http://127.0.0.1:8000/api/telemetry/hit",
            json={"serverId": "wingspan-backend", "count": 1},
            # headers={"Authorization": "Bearer YOUR_API_KEY"},  # uncomment if PI_API_KEY is set
        )
    except Exception:
        pass  # Never break wingspan-backend if the control panel is down

@app.middleware("http")
async def track_usage(request: Request, call_next):
    asyncio.create_task(_report_hit())
    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://wingspan-stats-tracker.vercel.app",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)

    now = time.monotonic()
    cutoff = now - WINDOW_SECONDS

    forwarded_for = request.headers.get("x-forwarded-for")
    client_ip = (
        forwarded_for.split(",")[0].strip()
        if forwarded_for
        else (request.client.host if request.client else "unknown")
    )

    # 1. Enforce global ceiling across the whole Raspberry Pi
    while global_requests and global_requests[0] < cutoff:
        global_requests.popleft()

    if len(global_requests) >= GLOBAL_LIMIT:
        return JSONResponse(
            status_code=429,
            content={"detail": "Server busy — global rate limit exceeded. Try again shortly."},
            headers={"Retry-After": "60"},
        )

    # 2. Enforce per-IP limit
    timestamps = ip_requests[client_ip]
    while timestamps and timestamps[0] < cutoff:
        timestamps.popleft()

    if len(timestamps) >= PER_IP_LIMIT:
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please wait a minute before trying again."},
            headers={"Retry-After": "60"},
        )

    # Clean up stale IP buckets so memory stays flat
    if len(ip_requests) > 1000:
        stale_ips = [ip for ip, q in ip_requests.items() if not q or q[-1] < cutoff]
        for ip in stale_ips:
            del ip_requests[ip]

    global_requests.append(now)
    timestamps.append(now)

    return await call_next(request)

@app.middleware("http")
async def verify_api_key(request: Request, call_next):
    if PI_API_SECRET and request.method != "OPTIONS":
        if request.headers.get("x-api-key") != PI_API_SECRET:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)

app.include_router(ledger_router)
app.include_router(trend_router)
app.include_router(high_score_router)
app.include_router(oracle_router)