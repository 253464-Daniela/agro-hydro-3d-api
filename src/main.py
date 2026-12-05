from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.core.config import get_settings
from src.modules.auth_users.router import router as auth_users_router
from src.modules.hydrology.router import router as hydrology_router
from src.modules.jobs.router import router as jobs_router
from src.modules.parcels_agro.router import router as parcels_agro_router
from src.modules.rainfall.router import router as rainfall_router
from src.modules.scenarios_reports.router import router as scenarios_reports_router
from src.modules.terrain_dem.router import router as terrain_dem_router

settings = get_settings()

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Sistema"])
async def healthcheck() -> dict[str, str]:
    """Endpoint de verificación de salud del servicio."""
    return {"status": "ok", "service": settings.APP_NAME, "version": settings.APP_VERSION}


app.include_router(auth_users_router, prefix=settings.API_V1_PREFIX)
app.include_router(parcels_agro_router, prefix=settings.API_V1_PREFIX)
app.include_router(terrain_dem_router, prefix=settings.API_V1_PREFIX)
app.include_router(rainfall_router, prefix=settings.API_V1_PREFIX)
app.include_router(hydrology_router, prefix=settings.API_V1_PREFIX)
app.include_router(scenarios_reports_router, prefix=settings.API_V1_PREFIX)
app.include_router(jobs_router, prefix=settings.API_V1_PREFIX)
