from fastapi import APIRouter, Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.api.routers.imagenes import leer_archivo
from app.core.config import settings
from app.core.database import get_db
from app.core.limiter import limiter
from app.core.security import create_access_token
from app.schemas.auth import (
    LoginIn,
    RegistroCliente,
    RegistroDistribuidor,
    TokenOut,
    UsuarioOut,
)
from app.services import auth as auth_service
from app.services import imagenes as imagenes_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _esquema_registro(modelo: type[BaseModel]) -> dict:
    """Documenta en Swagger el cuerpo del registro: form-data (con imagen opcional) o JSON."""
    esquema = modelo.model_json_schema()
    form = {
        "type": "object",
        "required": esquema.get("required", []),
        "properties": {
            **{k: v for k, v in esquema["properties"].items() if k != "imagen_url"},
            "imagen": {
                "type": "string",
                "format": "binary",
                "description": "Foto o logo, opcional (JPG, PNG o WebP, máximo 5 MB). Se sube a S3.",
            },
        },
    }
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {"schema": form},
                "application/json": {"schema": esquema},
            },
        }
    }


async def _leer_registro[M: BaseModel](request: Request, modelo: type[M]) -> tuple[M, bytes | None]:
    """Lee el registro como form-data (con el archivo `imagen` opcional) o como JSON."""
    tipo = request.headers.get("content-type", "")
    imagen = None
    if tipo.startswith(("multipart/form-data", "application/x-www-form-urlencoded")):
        form = await request.form()
        campos = {k: v for k, v in form.items() if isinstance(v, str) and v.strip() != ""}
        archivo = form.get("imagen")
        if isinstance(archivo, StarletteUploadFile) and archivo.filename:
            imagen = await leer_archivo(archivo) or None
    else:
        try:
            campos = await request.json()
        except ValueError:
            raise RequestValidationError(
                [{"type": "json_invalid", "loc": ("body",), "msg": "JSON inválido", "input": None}]
            ) from None
    try:
        data = modelo.model_validate(campos)
    except ValidationError as e:
        errores = e.errors(include_url=False, include_context=False)
        raise RequestValidationError(
            [{**err, "loc": ("body", *err["loc"])} for err in errores]
        ) from None
    return data, imagen


def _registrar(db: Session, data, imagen: bytes | None, registrar):
    """Sube la imagen (si viene) y crea la cuenta. Si la cuenta no se crea, borra la imagen."""
    if imagen is None:
        return registrar(db, data)
    url = imagenes_service.subir("perfil", imagen)
    try:
        return registrar(db, data.model_copy(update={"imagen_url": url}))
    except Exception:
        imagenes_service.borrar(url)
        raise


@router.post(
    "/registro/distribuidor",
    response_model=UsuarioOut,
    status_code=201,
    openapi_extra=_esquema_registro(RegistroDistribuidor),
)
@limiter.limit(settings.rate_limit_auth)
async def registro_distribuidor(request: Request, db: Session = Depends(get_db)):
    """Crea la cuenta de un distribuidor. Acepta **form-data** (con el archivo `imagen`
    opcional, que se sube a S3 y se guarda como `imagen_url`) o JSON. Los datos bancarios se
    agregan después con `POST /me/datos-bancarios`."""
    data, imagen = await _leer_registro(request, RegistroDistribuidor)
    dist = _registrar(db, data, imagen, auth_service.registrar_distribuidor)
    return UsuarioOut(id=dist.id_distribuidor, correo=dist.correo, rol="distribuidor")


@router.post(
    "/registro/cliente",
    response_model=UsuarioOut,
    status_code=201,
    openapi_extra=_esquema_registro(RegistroCliente),
)
@limiter.limit(settings.rate_limit_auth)
async def registro_cliente(request: Request, db: Session = Depends(get_db)):
    """Crea la cuenta de una cafetería. Acepta **form-data** (con el archivo `imagen`
    opcional, que se sube a S3 y se guarda como `imagen_url`) o JSON."""
    data, imagen = await _leer_registro(request, RegistroCliente)
    cliente = _registrar(db, data, imagen, auth_service.registrar_cliente)
    return UsuarioOut(id=cliente.id_cliente, correo=cliente.correo, rol="cliente")


@router.post("/login", response_model=TokenOut)
@limiter.limit(settings.rate_limit_auth)
def login(request: Request, data: LoginIn, db: Session = Depends(get_db)):
    user_id, rol = auth_service.autenticar(db, data.correo, data.contrasena, data.rol)
    return TokenOut(access_token=create_access_token(user_id, rol), rol=rol)
