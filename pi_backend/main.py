import os
import sys
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv()

from pi_backend.routes.ledger import router as ledger_router
from pi_backend.routes.trend import router as trend_router
from pi_backend.routes.high_score import router as high_score_router
from pi_backend.routes.oracle import router as oracle_router

PI_API_SECRET = os.getenv("PI_API_SECRET")

app = FastAPI()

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
async def verify_api_key(request: Request, call_next):
    if PI_API_SECRET and request.method != "OPTIONS":
        if request.headers.get("x-api-key") != PI_API_SECRET:
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)

app.include_router(ledger_router)
app.include_router(trend_router)
app.include_router(high_score_router)
app.include_router(oracle_router)