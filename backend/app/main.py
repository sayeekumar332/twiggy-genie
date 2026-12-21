from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api import router
from .db import engine
from .errors import ServiceError
from .models import Base, Restaurant
from .seed import seed


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create tables and load the dataset on first start, so a fresh deploy just works."""
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        if not session.scalar(select(func.count()).select_from(Restaurant)):
            seed(session)
    yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.http_status, content=exc.to_dict())


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
