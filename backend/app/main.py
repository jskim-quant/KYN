"""
KYN v2 백엔드 진입점.

로컬 실행: uvicorn app.main:app --reload --port 8000
"""
import os

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.api.v3 import caller
from app.api.v3 import router as v3_router

# 열쇠를 정한 서버(배포)에서는 API 설명 페이지를 열지 않는다
_open = {} if not os.getenv("KYN_API_TOKEN") else {"docs_url": None, "redoc_url": None, "openapi_url": None}
app = FastAPI(title="KYN v2 API", version="0.1.0", **_open)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001"],
    allow_methods=["*"],
    allow_headers=["*"],
)



@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(router, dependencies=[Depends(caller)])  # 예전 계산도 같은 접근 제어를 받는다
app.include_router(v3_router)
