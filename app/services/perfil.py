import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import NoAutenticado
from app.models import Cliente, Distribuidor
from app.schemas.perfil import DatosBancariosIn, DatosDistribuidor, PerfilOut


def obtener(db: Session, user: dict) -> PerfilOut:
    """Datos de quien tiene el token. Si el usuario ya no existe, el token deja de servir."""
    try:
        uid = uuid.UUID(user["sub"])
    except (KeyError, ValueError):
        raise NoAutenticado("Token inválido") from None

    if user.get("rol") == "distribuidor":
        d = db.get(Distribuidor, uid)
        if d is None:
            raise NoAutenticado("Usuario no encontrado")
        return PerfilOut(
            id=d.id_distribuidor,
            rol="distribuidor",
            nombre=d.nombre_encargado,
            negocio=d.nombre_marca,
            correo=d.correo,
            telefono=d.telefono,
            imagen_url=d.imagen_url,
            distribuidor=DatosDistribuidor(
                nombre_encargado=d.nombre_encargado,
                direccion_local=d.direccion_local,
                banco=d.banco,
                titular=d.titular,
                clabe=d.clabe,
                porcentaje_anticipo=float(d.porcentaje_anticipo),
            ),
        )

    if user.get("rol") == "cliente":
        c = db.get(Cliente, uid)
        if c is None:
            raise NoAutenticado("Usuario no encontrado")
        return PerfilOut(
            id=c.id_cliente,
            rol="cliente",
            nombre=c.nombre,
            negocio=c.nombre,
            correo=c.correo,
            telefono=c.telefono,
            imagen_url=c.imagen_url,
        )

    raise NoAutenticado("Token inválido")


def _tiene_datos_bancarios(d: Distribuidor) -> bool:
    return bool(d.banco and d.titular and d.clabe)


def crear_datos_bancarios(
    db: Session, id_distribuidor: uuid.UUID, data: DatosBancariosIn
) -> PerfilOut:
    """Registra por primera vez los datos bancarios del distribuidor con la sesión iniciada."""
    from fastapi import HTTPException, status

    d = db.get(Distribuidor, id_distribuidor)
    if d is None:
        raise NoAutenticado("Usuario no encontrado")
    if _tiene_datos_bancarios(d):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Los datos bancarios ya fueron registrados; usa PUT /me/datos-bancarios para actualizarlos.",
        )
    d.banco, d.titular, d.clabe = data.banco, data.titular, data.clabe
    db.commit()
    return obtener(db, {"sub": str(id_distribuidor), "rol": "distribuidor"})


def actualizar_datos_bancarios(
    db: Session, id_distribuidor: uuid.UUID, data: DatosBancariosIn
) -> PerfilOut:
    """Actualiza los datos bancarios ya registrados del distribuidor."""
    from fastapi import HTTPException, status

    d = db.get(Distribuidor, id_distribuidor)
    if d is None:
        raise NoAutenticado("Usuario no encontrado")
    if not _tiene_datos_bancarios(d):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Aún no tienes datos bancarios registrados; usa POST /me/datos-bancarios primero.",
        )
    d.banco, d.titular, d.clabe = data.banco, data.titular, data.clabe
    db.commit()
    return obtener(db, {"sub": str(id_distribuidor), "rol": "distribuidor"})


def guardar_datos_bancarios(
    db: Session, id_distribuidor: uuid.UUID, data: DatosBancariosIn
) -> PerfilOut:
    """Alias de compatibilidad para guardar/reemplazar datos bancarios."""
    d = db.get(Distribuidor, id_distribuidor)
    if d is None:
        raise NoAutenticado("Usuario no encontrado")
    d.banco, d.titular, d.clabe = data.banco, data.titular, data.clabe
    db.commit()
    return obtener(db, {"sub": str(id_distribuidor), "rol": "distribuidor"})


def guardar_imagen(db: Session, user: dict, url: str) -> PerfilOut:
    """Guarda la URL de la imagen (ya subida a S3) en el perfil del cliente o distribuidor."""
    try:
        uid = uuid.UUID(user["sub"])
    except (KeyError, ValueError):
        raise NoAutenticado("Token inválido") from None
    modelo = Distribuidor if user.get("rol") == "distribuidor" else Cliente
    cuenta = db.get(modelo, uid)
    if cuenta is None:
        raise NoAutenticado("Usuario no encontrado")
    cuenta.imagen_url = url
    db.commit()
    return obtener(db, user)
