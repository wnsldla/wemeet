from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv


load_dotenv(Path(__file__).with_name(".env"))

from database import init_db
from routers import campaigns, guidelines, results, videos


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="WeMeet UGC Guideline Evaluator",
    description="MP4 증거, 정규화 JSON, 캠페인 프롬프트로 UGC 가이드라인 준수 여부를 평가하는 API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(campaigns.router)
app.include_router(guidelines.router)
app.include_router(videos.router)
app.include_router(results.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
