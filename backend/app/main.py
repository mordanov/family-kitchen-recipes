import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

from app.api import auth, recipes, menus, settings as settings_router, warehouse, members, directories
from app.database import engine
from app import models
from app.services import search as search_svc


@asynccontextmanager
async def lifespan(app: FastAPI):
    search_svc.setup_index()
    async with AsyncSession(engine) as session:
        result = await session.execute(select(models.Recipe))
        all_recipes = result.scalars().all()
    await asyncio.to_thread(search_svc.bg_reindex_all, all_recipes)
    yield


app = FastAPI(title="Family Recipes", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(recipes.router, prefix="/api/recipes", tags=["recipes"])
app.include_router(menus.router, prefix="/api/menus", tags=["menus"])
app.include_router(settings_router.router, prefix="/api/settings", tags=["settings"])
app.include_router(warehouse.router, prefix="/api/warehouse", tags=["warehouse"])
app.include_router(members.router, prefix="/api/members", tags=["members"])
app.include_router(directories.router, prefix="/api/directories", tags=["directories"])

# Static files for uploaded images
os.makedirs("/app/uploads", exist_ok=True)
os.makedirs("/app/documents", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="/app/uploads"), name="uploads")
app.mount("/documents", StaticFiles(directory="/app/documents"), name="documents")

@app.get("/api/health")
async def health():
    return {"status": "ok"}
