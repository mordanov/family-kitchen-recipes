import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

from app.api import auth, recipes, menus, members, directories
from app.integrations.miveralta import recipes as miveralta_recipes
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
app.include_router(members.router, prefix="/api/members", tags=["members"])
app.include_router(directories.router, prefix="/api/directories", tags=["directories"])
app.include_router(
    miveralta_recipes.router,
    prefix="/api/integrations/miveralta/v1/recipes",
    tags=["Miveralta recipe integration v1"],
)

# Legacy static files remain available; scoped assets use authenticated recipe routes.
app.mount("/uploads", StaticFiles(directory="/app/uploads", check_dir=False), name="uploads")
app.mount("/documents", StaticFiles(directory="/app/documents", check_dir=False), name="documents")

@app.get("/api/health")
async def health():
    return {"status": "ok"}
