import uuid

from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_distribuidor
from app.api.routers.imagenes import leer_archivo
from app.core.database import get_db
from app.core.limiter import limiter
from app.schemas.perfil import DatosBancariosIn, PerfilOut
from app.services import imagenes as imagenes_service
from app.services import perfil as perfil_service

router = APIRouter(tags=["auth"])


@router.get("/me", response_model=PerfilOut)
@limiter.limit("60/minute")
def mi_perfil(
    request: Request,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Quién tiene la sesión abierta. Alimenta la cabecera de todas las pantallas
    (nombre y negocio) y, para el distribuidor, trae también sus datos bancarios y
    su porcentaje de anticipo."""
    return perfil_service.obtener(db, user)


@router.post("/me/datos-bancarios", response_model=PerfilOut, status_code=201)
@limiter.limit("10/minute")
def crear_datos_bancarios(
    request: Request,
    data: DatosBancariosIn,
    db: Session = Depends(get_db),
    id_distribuidor: uuid.UUID = Depends(require_distribuidor),
):
    """Registra por primera vez los datos bancarios del distribuidor (banco, titular y CLABE de
    18 dígitos) una vez iniciada la sesión."""
    return perfil_service.crear_datos_bancarios(db, id_distribuidor, data)


@router.put("/me/datos-bancarios", response_model=PerfilOut)
@limiter.limit("10/minute")
def actualizar_datos_bancarios(
    request: Request,
    data: DatosBancariosIn,
    db: Session = Depends(get_db),
    id_distribuidor: uuid.UUID = Depends(require_distribuidor),
):
    """Actualiza los datos bancarios existentes del distribuidor con la sesión iniciada."""
    return perfil_service.actualizar_datos_bancarios(db, id_distribuidor, data)


@router.put("/me/imagen", response_model=PerfilOut)
@limiter.limit("10/minute")
async def cambiar_imagen(
    request: Request,
    archivo: UploadFile = File(),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Sube la foto o el logo de quien tiene la sesión (JPG, PNG o WebP, máximo 5 MB) a S3 y
    guarda su URL en el perfil. Reemplaza la anterior. Devuelve el perfil actualizado."""
    url = imagenes_service.subir("perfil", await leer_archivo(archivo))
    return perfil_service.guardar_imagen(db, user, url)
