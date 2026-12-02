"""Imágenes en S3: el archivo va al bucket y la base solo guarda su URL.

Tipos de archivo:
- producto y perfil: públicos (se muestran en el catálogo y en la cabecera). JPG, PNG o WebP.
- comprobante: privado (pagos y reembolsos). JPG, PNG o PDF. Al devolverlo en la API se
  cambia por un enlace firmado que vence a los `comprobante_url_minutos`.

El tipo real se detecta por los primeros bytes del archivo, no por su nombre ni por el
Content-Type que manda el navegador.
"""

import logging
import uuid
from typing import Literal
from urllib.parse import urlparse

from app.core.config import settings
from app.core.exceptions import AppError

TipoImagen = Literal["producto", "perfil", "comprobante"]

_CARPETA = {"producto": "productos", "perfil": "perfiles", "comprobante": "comprobantes"}
_PERMITIDOS = {
    "producto": {"jpg", "png", "webp"},
    "perfil": {"jpg", "png", "webp"},
    "comprobante": {"jpg", "png", "pdf"},
}
_CONTENT_TYPE = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "pdf": "application/pdf",
}

_cliente = None
logger = logging.getLogger(__name__)


class ArchivoInvalido(AppError):
    status_code = 415


class ArchivoMuyGrande(AppError):
    status_code = 413


class AlmacenamientoNoConfigurado(AppError):
    status_code = 503


def _s3():
    """Cliente de S3 (se crea una sola vez). Usa el rol de la instancia, sin llaves."""
    global _cliente
    if _cliente is None:
        import boto3

        _cliente = boto3.client("s3", region_name=settings.aws_region)
    return _cliente


def detectar_formato(datos: bytes) -> str | None:
    """Formato real del archivo según sus primeros bytes."""
    if datos.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if datos.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(datos) >= 12 and datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "webp"
    if datos.startswith(b"%PDF-"):
        return "pdf"
    return None


def max_bytes() -> int:
    return settings.imagen_max_mb * 1024 * 1024


def _url(key: str) -> str:
    return f"https://{settings.s3_imagenes_bucket}.s3.{settings.aws_region}.amazonaws.com/{key}"


def subir(tipo: TipoImagen, datos: bytes) -> str:
    """Valida el archivo, lo sube a S3 y devuelve la URL que se guarda en la base."""
    if not settings.s3_imagenes_bucket:
        raise AlmacenamientoNoConfigurado("La subida de imágenes no está configurada")
    if not datos:
        raise ArchivoInvalido("El archivo está vacío")
    if len(datos) > max_bytes():
        raise ArchivoMuyGrande(f"El archivo pasa de {settings.imagen_max_mb} MB")
    formato = detectar_formato(datos)
    if formato not in _PERMITIDOS[tipo]:
        permitidos = ", ".join(sorted(f.upper() for f in _PERMITIDOS[tipo]))
        raise ArchivoInvalido(f"Formato no permitido para {tipo}: usa {permitidos}")

    key = f"{_CARPETA[tipo]}/{uuid.uuid4().hex}.{formato}"
    extra = {"ContentType": _CONTENT_TYPE[formato]}
    if tipo != "comprobante":
        extra["CacheControl"] = "public, max-age=31536000, immutable"  # el nombre nunca se reusa
    _s3().put_object(Bucket=settings.s3_imagenes_bucket, Key=key, Body=datos, **extra)
    return _url(key)


def _key_propia(url: str | None) -> str | None:
    """Si la URL es de nuestro bucket, devuelve la ruta del objeto."""
    if not url or not settings.s3_imagenes_bucket:
        return None
    partes = urlparse(url)
    hosts = {
        f"{settings.s3_imagenes_bucket}.s3.{settings.aws_region}.amazonaws.com",
        f"{settings.s3_imagenes_bucket}.s3.amazonaws.com",
    }
    if partes.scheme != "https" or partes.netloc not in hosts:
        return None
    return partes.path.lstrip("/")


def url_para_mostrar(url: str | None) -> str | None:
    """Los comprobantes de nuestro bucket son privados: se devuelven con un enlace firmado.
    Cualquier otra URL (imágenes públicas o enlaces externos) se devuelve tal cual."""
    key = _key_propia(url)
    if key is None or not key.startswith(f"{_CARPETA['comprobante']}/"):
        return url
    return _s3().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.s3_imagenes_bucket, "Key": key},
        ExpiresIn=settings.comprobante_url_minutos * 60,
    )


def borrar(url: str) -> None:
    """Borra un archivo de nuestro bucket (por ejemplo, si el registro no se completó)."""
    key = _key_propia(url)
    if key is None:
        return
    try:
        _s3().delete_object(Bucket=settings.s3_imagenes_bucket, Key=key)
    except Exception:  # limpieza: no debe ocultar el error original
        logger.warning("No se pudo borrar %s de S3", key)
