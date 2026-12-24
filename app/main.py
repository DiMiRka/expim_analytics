from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.db.connection import connect, create_schema
from app.inventory.seed import seed
from app.web import assistant_routes, operation_routes, report_routes, sync_routes

STATIC = Path(__file__).parent / "web" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    with connect() as conn:
        create_schema(conn)
        seed(conn)
    yield


app = FastAPI(title="EXPIM", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(report_routes.router)
app.include_router(operation_routes.router)
app.include_router(sync_routes.router)
app.include_router(assistant_routes.router)
