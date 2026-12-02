import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.textos import Texto


class DatosDistribuidor(BaseModel):
    """Solo para el rol distribuidor."""

    nombre_encargado: str
    direccion_local: str
    banco: str | None
    titular: str | None
    clabe: str | None
    porcentaje_anticipo: float


class DatosBancariosIn(BaseModel):
    """Datos para recibir las transferencias del anticipo. Los tres son obligatorios."""

    banco: Texto = Field(min_length=1, max_length=100)
    titular: Texto = Field(min_length=1, max_length=200)
    clabe: str = Field(pattern=r"^[0-9]{18}$")

    @field_validator("banco", "titular")
    @classmethod
    def no_vacio(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("No puede estar vacío")
        return v


class PerfilOut(BaseModel):
    id: uuid.UUID
    rol: Literal["cliente", "distribuidor"]
    nombre: str  # lo que muestra la cabecera: el encargado (distribuidor) o el negocio (cliente)
    negocio: str  # nombre de la marca (distribuidor) o de la cafetería (cliente)
    correo: str
    telefono: str
    imagen_url: str | None = None  # logo o foto del registro (opcional)
    distribuidor: DatosDistribuidor | None = None
