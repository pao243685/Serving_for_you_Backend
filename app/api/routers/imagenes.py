from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.core.limiter import limiter
from app.services import imagenes as imagenes_service

router = APIRouter(tags=["imagenes"])


class ImagenOut(BaseModel):
    url: str


async def leer_archivo(archivo: UploadFile) -> bytes:
    """Lee el archivo sin pasar del límite (un byte más basta para saber que es demasiado)."""
    return await archivo.read(imagenes_service.max_bytes() + 1)


@router.post("/imagenes", response_model=ImagenOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def subir_imagen(
    request: Request,
    tipo: Literal["producto", "perfil", "comprobante"] = Form(),
    archivo: UploadFile = File(),
    user: dict = Depends(get_current_user),
):
    """Sube un archivo a S3 y devuelve su URL. Esa URL es la que después se manda en
    `imagen_url` (productos) o `comprobante_url` (pagos y reembolsos): la base solo guarda
    la URL. Para la foto o logo del perfil usa `PUT /me/imagen`, que sube y guarda en un paso.

    - `producto`: solo distribuidores. JPG, PNG o WebP.
    - `perfil`: JPG, PNG o WebP.
    - `comprobante`: JPG, PNG o PDF. Es privado: al consultarlo, la API devuelve un enlace
      temporal.

    Máximo 5 MB. El formato se revisa por el contenido del archivo, no por su nombre."""
    if tipo == "producto" and user.get("rol") != "distribuidor":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Solo los distribuidores suben imágenes de productos"
        )
    datos = await leer_archivo(archivo)
    return ImagenOut(url=imagenes_service.subir(tipo, datos))
