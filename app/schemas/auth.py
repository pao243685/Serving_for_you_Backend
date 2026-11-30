import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.textos import Contrasena, Texto, TextoLargo, UrlHttps

Telefono = Field(pattern=r"^[0-9]{10}$")


class RegistroCliente(BaseModel):
    nombre: Texto = Field(min_length=1, max_length=200)
    correo: EmailStr
    contrasena: Contrasena = Field(min_length=8, max_length=128)
    telefono: str = Telefono
    imagen_url: UrlHttps | None = None  # logo o foto, opcional

    @field_validator("nombre")
    @classmethod
    def nombre_no_vacio(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("No puede estar vacío")
        return v


class RegistroDistribuidor(BaseModel):
    nombre_marca: Texto = Field(min_length=1, max_length=100)
    nombre_encargado: Texto = Field(min_length=1, max_length=200)
    correo: EmailStr
    contrasena: Contrasena = Field(min_length=8, max_length=128)
    telefono: str = Telefono
    direccion_local: TextoLargo = Field(min_length=1, max_length=500)
    terminos_condiciones: bool
    porcentaje_anticipo: float = Field(default=50, gt=0, le=100)
    imagen_url: UrlHttps | None = None  # logo o foto, opcional
    # Los datos bancarios ya no se piden aquí: el distribuidor los agrega después, ya dentro
    # de la plataforma, con PUT /me/datos-bancarios.

    @field_validator("nombre_marca", "nombre_encargado", "direccion_local")
    @classmethod
    def no_vacio(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("No puede estar vacío")
        return v

    @field_validator("terminos_condiciones")
    @classmethod
    def acepta_terminos(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Debes aceptar los términos y condiciones")
        return v


class LoginIn(BaseModel):
    correo: EmailStr
    contrasena: str = Field(min_length=1, max_length=128)
    # Opcional: si no viene, se busca el correo en distribuidores y luego en clientes
    rol: Literal["distribuidor", "cliente"] | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    rol: str


class UsuarioOut(BaseModel):
    id: uuid.UUID
    correo: str
    rol: str
