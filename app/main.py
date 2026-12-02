from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.exc import DataError

from app.api.docs import DESCRIPCION, SWAGGER_UI, TAGS, instalar_openapi
from app.api.routers import (
    auth,
    distribuidores,
    imagenes,
    lotes,
    pagos,
    pedidos,
    pedidos_distribuidor,
    perfil,
    productos,
)
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.middleware import origin_firewall

app = FastAPI(
    title="Serving for you API",
    version="1.1.0",
    summary="API del portal mayorista de repostería y panadería",
    description=DESCRIPCION,
    openapi_tags=TAGS,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
    swagger_ui_parameters=SWAGGER_UI,
)
instalar_openapi(app)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


# Errores de negocio (los lanzan los services) -> respuesta HTTP
@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


# Texto que PostgreSQL no acepta (p. ej. NUL en un parámetro): 422, no 500
@app.exception_handler(DataError)
async def data_error_handler(request: Request, exc: DataError):
    return JSONResponse({"detail": "Datos no válidos"}, status_code=422)


# Firewall de origen (se activa cuando llenes ALLOWED_ORIGINS)
app.middleware("http")(origin_firewall)

# CORS va al final
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth.router)
app.include_router(distribuidores.router)
app.include_router(productos.router)
app.include_router(lotes.router)
app.include_router(pedidos.router)
app.include_router(pagos.router)
app.include_router(pedidos_distribuidor.router)
app.include_router(perfil.router)
app.include_router(imagenes.router)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
