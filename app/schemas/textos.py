"""Tipos de texto para las entradas de la API.

Lista blanca: letras (con acentos y ñ), dígitos, espacios y una puntuación común.
Se rechazan <, >, llaves, barra invertida, emojis, caracteres de control,
NUL y caracteres invisibles o de dirección (bidi, ancho cero).
"""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator, HttpUrl

PUNTUACION = set(".,;:'\"()&-_/#°ºª!¡?¿%+@*$") | {"\u2018", "\u2019", "\u201c", "\u201d"}
_SALTOS = {"\n", "\r", "\t"}


def _permitido(c: str, multilinea: bool) -> bool:
    if c == " " or c in PUNTUACION:
        return True
    if multilinea and c in _SALTOS:
        return True
    return unicodedata.category(c)[0] in ("L", "M", "N")


def _limpiar(v: str, multilinea: bool) -> str:
    v = unicodedata.normalize("NFC", v).strip()
    malos = sorted({c for c in v if not _permitido(c, multilinea)})
    if malos:
        visibles = " ".join(repr(c) if not c.isprintable() else c for c in malos[:5])
        raise ValueError(f"Contiene caracteres no permitidos: {visibles}")
    return v


def _linea(v: str) -> str:
    return _limpiar(v, multilinea=False)


def _multilinea(v: str) -> str:
    return _limpiar(v, multilinea=True)


def _contrasena(v: str) -> str:
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in v):
        raise ValueError("La contraseña contiene caracteres no permitidos")
    return v


def _https(v: HttpUrl) -> HttpUrl:
    if v.scheme != "https":
        raise ValueError("La URL debe usar https")
    if len(str(v)) > 2048:
        raise ValueError("La URL es demasiado larga")
    return v


Texto = Annotated[str, AfterValidator(_linea)]
TextoLargo = Annotated[str, AfterValidator(_multilinea)]
Contrasena = Annotated[str, AfterValidator(_contrasena)]
UrlHttps = Annotated[HttpUrl, AfterValidator(_https)]
