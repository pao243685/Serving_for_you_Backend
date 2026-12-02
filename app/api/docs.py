"""Documentación de la API: guía para el front, errores, ejemplos y requisitos por endpoint.

Todo se agrega al esquema OpenAPI cuando alguien abre /docs o /openapi.json, así los routers
no se llenan de texto. Dos cosas se calculan solas y no se pueden desactualizar:
  * qué endpoints piden token y de qué rol (se lee de las dependencias de cada ruta);
  * los ejemplos (se validan contra los modelos reales; si uno ya no cuadra se omite y
    se avisa en el log, nunca se muestra un ejemplo falso).
Lo único escrito a mano son los mensajes de error por endpoint (ERRORES) y la guía.
"""

import logging
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

try:  # FastAPI recientes: los routers incluidos ya no se aplanan en app.routes
    from fastapi.routing import iter_route_contexts
except ImportError:  # versiones anteriores: app.routes ya trae cada APIRoute
    iter_route_contexts = None

from app.api.deps import get_current_user, require_cliente, require_distribuidor
from app.core.config import settings
from app.schemas.auth import LoginIn, RegistroCliente, RegistroDistribuidor, TokenOut
from app.schemas.lote import LoteCreate
from app.schemas.pago import ComprobanteIn, LiquidacionIn, RechazarIn, ValidarAnticipoIn
from app.schemas.pedido import CancelarIn, PedidoCreate, PedidoOut
from app.schemas.pedido_distribuidor import (
    CancelarProveedorIn,
    PedidoManualCobroUnicoIn,
    PedidoManualIn,
)
from app.schemas.perfil import DatosBancariosIn
from app.schemas.producto import ProductoCreate

log = logging.getLogger(__name__)

_METODOS = {"get", "post", "put", "patch", "delete"}
_PLURAL = {"cliente": "clientes", "distribuidor": "distribuidores"}

# ---------------------------------------------------------------- guía (descripción general)

_GUIA = """
API del portal mayorista **Serving for You**: distribuidores de repostería y panadería artesanal
que venden a cafeterías.

## Empezar en 3 pasos

1. `POST /auth/login` con correo y contraseña. Devuelve `access_token` y `rol`.
2. Manda el token en cada petición: `Authorization: Bearer <access_token>`.
   Aquí en Swagger: botón **Authorize** (arriba a la derecha) y pega solo el token.
3. El token dura __TTL__ minutos. Al expirar la API responde `401`: hay que iniciar sesión otra vez.

Hay dos roles y cada endpoint indica cuál exige:
**cliente** (la cafetería que compra) y **distribuidor** (quien produce y vende).
El front no necesita preguntar el rol al iniciar sesión: la respuesta de login ya lo trae.

## Convenciones

| Tema | Regla |
|---|---|
| Identificadores | UUID. |
| Fechas | ISO 8601 con zona, siempre en UTC (`2026-05-17T15:00:00Z`). Al **enviar** una fecha, incluye la zona (`Z` o `-06:00`); sin zona se toma como UTC. Convierte a hora local solo al mostrar. |
| Dinero | Pesos mexicanos (MXN) como número con 2 decimales. |
| Paginación | `page` (desde 1) y `page_size`. Las respuestas traen `total` y `total_pages`. |
| Errores de negocio | `{"detail": "mensaje en español listo para mostrar"}` con 400, 401, 403, 404 o 409. |
| Errores de validación | `422` con `detail` como lista: `[{"loc": ["body", "campo"], "msg": "...", "type": "..."}]`. |
| Límite de peticiones | `429` con `{"error": "..."}`. Login y registro permiten __RATE__ por IP; el resto tiene su propio límite por minuto. |
| Imágenes y comprobantes | La API no recibe archivos: se mandan como **enlaces https**. Los comprobantes deben terminar en `.jpg`, `.jpeg`, `.png` o `.pdf`. |
| Cliente tipado | `/openapi.json` sirve para generar tipos, por ejemplo `npx openapi-typescript <url>/openapi.json`. |

## Flujo de un pedido

`estatus` dice en qué etapa va y `paso` es el número del stepper de la pantalla (1 a 4).

| estatus | paso | Qué significa | Cómo avanza |
|---|---|---|---|
| `PENDIENTE` | 1 | Creado, falta el comprobante del anticipo (o fue rechazado). | El cliente envía el comprobante, o cancela. |
| `POR_VALIDAR` | 1 | Comprobante enviado. | El distribuidor lo valida (pasa a `EN_PROCESO`) o lo rechaza (vuelve a `PENDIENTE`). |
| `EN_PROCESO` | 2 | Anticipo confirmado, en preparación. | El distribuidor completa el armado y pasa a `EN_ENVIO`, o confirma la entrega directo (`ENTREGADO`) si la cafetería pasa a recogerlo (entrega en mostrador). El cliente o el distribuidor aún pueden cancelar. Si cancela el cliente, el anticipo queda retenido (no se reembolsa) y debe aceptarlo con `acepto_retencion: true`; si cancela el distribuidor, lo reembolsa. |
| `EN_ENVIO` | 3 | En ruta. **Ya no se puede cancelar.** | El distribuidor confirma la entrega. |
| `ENTREGADO` | 4 | Entregado. | Fin. El saldo se liquida contra entrega. |
| `CANCELADO` | `null` | Cancelado por el cliente o el proveedor. | Si ya había pagos confirmados (anticipo y, si se pagó, el final), queda `reembolso_pendiente` con `monto_por_reembolsar` hasta registrar la devolución. |

- Los pedidos son **por encargo**: se aceptan aunque no haya existencias. El stock se verifica y se descuenta
  cuando el pedido sale de preparación (`completar-armado`, o `confirmar-entrega` desde `EN_PROCESO`): se toma de
  los lotes que caducan antes y, si algún producto no alcanza, responde 409 con los faltantes, no se descuenta
  nada y el pedido sigue `EN_PROCESO` (el distribuidor registra el lote y reintenta). Solo la venta directa
  (cobro único) descuenta al crearse. Como cancelar solo se puede hasta `EN_PROCESO`, no hay stock que devolver.
- El **anticipo** es el `porcentaje_anticipo` del distribuidor (50 % por defecto) y siempre es por transferencia.
  El **saldo** se cobra contra entrega, en efectivo o por transferencia.
- `estado_cobro` resume el dinero de un pedido; úsalo para las etiquetas de la pantalla de cobranza.
- `acciones` indica qué botones habilitar según el estado del pedido (por ejemplo `completar_armado` o
  `cancelar_cliente`). La API valida el rol, así que cada acción solo la ejecuta quien corresponde.

## Qué endpoints usa cada pantalla

| Pantalla | Endpoints |
|---|---|
| Iniciar sesión y registro | `POST /auth/login`, `POST /auth/registro/cliente`, `POST /auth/registro/distribuidor` |
| Cabecera de todas las pantallas | `GET /me` (nombre y negocio de quien inició sesión) |
| Datos bancarios del distribuidor | `POST /me/datos-bancarios` (alta inicial) y `PUT /me/datos-bancarios` (actualización) después del registro |
| Catálogo para cafeterías | `GET /distribuidores`, `GET /distribuidores/{id}/productos` (filtros `categoria`, `unidad_medida`, `q`), `POST /pedidos` |
| Mis pedidos y rastreo | `GET /mis-pedidos?tab=`, `GET /pedidos/{id}`, `POST /pedidos/{id}/cancelar`, `POST /pedidos/{id}/anticipo/comprobante` |
| Catálogo de repostería (distribuidor) | `GET /mis-productos`, `POST /productos`, `PATCH /productos/{id}`, `DELETE /productos/{id}`, `GET /categorias` |
| Lotes y caducidades (y su modal) | `GET /lotes`, `POST /lotes`, `PATCH /lotes/{id}`, `DELETE /lotes/{id}`, `GET /productos/{id}/lotes` |
| Cobranza y anticipos | `GET /cobranza?tab=&q=`, `POST /pedidos/{id}/anticipo/validar`, `POST /pedidos/{id}/anticipo/rechazar`, `POST /pedidos/{id}/liquidacion`, `POST /pedidos/{id}/reembolso` |
| Pedidos en curso (distribuidor) | `GET /pedidos?tab=&q=`, `POST /pedidos/{id}/completar-armado`, `POST /pedidos/{id}/confirmar-entrega`, `POST /pedidos/{id}/cancelar-proveedor`, `POST /pedidos/manual` (Generar orden manual), `POST /pedidos/manual-cobro-unico` (venta directa, un solo pago) |

## Lo que el diseño pide y la base de datos no guarda

- `folio` (`PED-1A2B3C4D`) y `codigo_lote` (`LT-1A2B3C4D`) se **derivan del id**; no se pueden elegir ni editar.
- La barra de un lote usa `cantidad_inicial` y `porcentaje_disponible`, que se **calculan**: lo que queda más las
  unidades en pedidos no cancelados. Si ajustas las existencias a mano con `PATCH /lotes/{id}`, la inicial
  cambia en la misma cantidad.
- No hay pago con tarjeta: el anticipo es transferencia y el saldo, efectivo o transferencia.
- Un negocio es un cliente: no hay varias sucursales. La "sucursal" del diseño es el nombre del cliente.
- El cliente no guarda dirección: la de entrega se escribe en cada pedido (`direccion_entrega`) y el front puede
  recordar la última. El distribuidor sí tiene `direccion_local`, visible en su ficha pública.
- Filtros de catálogo: `unidad_medida` (PZ, KG, L), `tamano` (PEQUEÑO, MEDIANO, GRANDE), `categoria` y `q`.
- "Sin merma" no existe. "Verificado" por línea puede mostrarse en todas las líneas de un pedido en ruta o
  entregado, porque solo sale a ruta tras completar el armado. En una entrega en mostrador (EN_PROCESO directo a
  ENTREGADO) ese paso se salta: ahí conviene no mostrarlo. El historial de cancelación es un solo registro:
  `cancelado_por`, `motivo_cancelacion` y `fecha_cancelacion`.
- Horas del stepper de un pedido: paso 1 = `fecha_realizacion`; paso 2 (en preparación) = `fecha_validacion` del
  pago ANTICIPO; paso 4 = `fecha_entrega_real`. La hora de "En ruta" (paso 3) no se guarda.
- La orden manual se captura con el correo de un cliente que ya esté registrado.
- `POST /pedidos/manual-cobro-unico` es la venta directa: sin anticipo ni saldo, con un solo pago por el 100 %
  (EFECTIVO, o TRANSFERENCIA con comprobante). El pedido nace `ENTREGADO` (paso 4) con `estado_cobro` PAGADO, descuenta
  stock al momento (409 si no alcanza) y trae un único pago de tipo `FINAL` (no hay pago `ANTICIPO`). No se
  admite tarjeta.
  `correo_cliente` es opcional: sin él, la venta va a nombre del cliente genérico «Venta de mostrador» (compradores sin
  cuenta; no se puede iniciar sesión con él) y `direccion_entrega` también es opcional (por defecto «Venta en
  mostrador»): úsala para anotar el nombre del comprador. Con correo, va a nombre de ese cliente registrado.
  El stepper de estos pedidos no tiene pasos 2 ni 3: muéstralos como omitidos.
- `GET /me` devuelve `nombre` (el encargado, o el negocio si eres cliente), `negocio` e `imagen_url` (el logo o
  la foto que se mandó al registrarse, o `null`). No hay cargo ("Operaciones & Logística", "Gerente Operativo").
- Los dos registros (`/auth/registro/cliente` y `/auth/registro/distribuidor`) aceptan `imagen_url` (opcional, un
  enlace http o https). El distribuidor ya no manda `banco`, `titular` ni `clabe` al registrarse: los guarda
  después con `PUT /me/datos-bancarios` (los tres son obligatorios y la `clabe` lleva 18 dígitos). Mientras no
  los guarde, `GET /me` trae `banco`, `titular` y `clabe` en `null` y la cafetería no sabrá a dónde transferir
  el anticipo: pídele que los capture al entrar por primera vez.
- En el carrito, el anticipo se calcula con `distribuidor.porcentaje_anticipo`, que viene en el catálogo.
- `stock_disponible` es la suma de los lotes sin vencer. Es solo informativo: los pedidos son por encargo, así que
  **no limites el contador del carrito** con ese número (puedes mostrar «Por encargo» cuando sea 0).
- Los números de las pestañas de los catálogos vienen en `conteos` (por unidad y por categoría).
"""

DESCRIPCION = _GUIA.replace("__TTL__", str(settings.jwt_expire_minutes)).replace(
    "__RATE__", settings.rate_limit_auth
)

TAGS = [
    {
        "name": "auth",
        "description": "Registro, inicio de sesión y perfil (`GET /me`). Aquí se obtiene el token.",
    },
    {
        "name": "distribuidores",
        "description": "Lo que ve una cafetería: distribuidores disponibles y el catálogo de cada uno.",
    },
    {
        "name": "productos",
        "description": "Catálogo del distribuidor: alta, edición, desactivación y borrado de productos.",
    },
    {
        "name": "lotes",
        "description": "Lotes de producción y fechas de caducidad (solo distribuidor). "
        "El stock disponible de un producto es la suma de sus lotes sin vencer.",
    },
    {
        "name": "pedidos",
        "description": "Pedidos de las cafeterías: crear, consultar, rastrear y cancelar.",
    },
    {
        "name": "pagos",
        "description": "Anticipo, liquidación y reembolsos, y la pantalla de cobranza del distribuidor.",
    },
    {
        "name": "imagenes",
        "description": "Subida de imágenes y comprobantes a S3. La base solo guarda la URL que "
        "devuelve `POST /imagenes`; la foto del perfil se cambia con `PUT /me/imagen`.",
    },
    {"name": "health", "description": "Verificación de que el servidor está vivo."},
]

SWAGGER_UI = {
    "persistAuthorization": True,  # el token sobrevive a recargar la página
    "displayRequestDuration": True,
    "docExpansion": "list",
    "filter": True,  # cuadro de búsqueda por etiqueta
    "tryItOutEnabled": True,
}

# ---------------------------------------------------------------- errores por endpoint
# {(método, ruta): {código: (descripción, [mensajes de ejemplo])}}
# El 401 y el 403 de los endpoints con token se agregan solos.

_NO_EXISTE = "No existe, o no te pertenece"
_DUPLICADO = "Ya tienes un producto con ese nombre, unidad y tamaño (revisa también los desactivados)"
_EN_PEDIDOS = (
    "Este producto ya aparece en pedidos y no se puede borrar. "
    'Desactívalo con PATCH /productos/{id} y {"activo": false}'
)
_SIN_ANTICIPO_VALIDABLE = "Este pedido no tiene un anticipo esperando validación"


def _e(descripcion: str, *mensajes: str) -> tuple[str, list[str]]:
    return (descripcion, list(mensajes))


ERRORES: dict[tuple[str, str], dict[int, tuple[str, list[str]]]] = {
    ("POST", "/auth/registro/distribuidor"): {
        409: _e("El correo ya existe", "Ese correo ya está registrado")
    },
    ("POST", "/auth/registro/cliente"): {
        409: _e("El correo ya existe", "Ese correo ya está registrado")
    },
    ("POST", "/auth/login"): {
        401: _e("Credenciales incorrectas", "Correo o contraseña incorrectos")
    },
    ("GET", "/distribuidores/{id_distribuidor}/productos"): {
        404: _e(_NO_EXISTE, "Distribuidor no encontrado")
    },
    ("POST", "/productos"): {409: _e("Ya existe un producto igual", _DUPLICADO)},
    ("PATCH", "/productos/{id_producto}"): {
        404: _e(_NO_EXISTE, "Producto no encontrado"),
        409: _e("Quedaría igual a otro producto", _DUPLICADO),
    },
    ("DELETE", "/productos/{id_producto}"): {
        404: _e(_NO_EXISTE, "Producto no encontrado"),
        409: _e(
            "Tiene pedidos o registros ligados",
            _EN_PEDIDOS,
            "No se pudo borrar el producto porque tiene registros ligados",
        ),
    },
    ("POST", "/lotes"): {
        404: _e("El producto no existe o no es tuyo", "Producto no encontrado"),
        409: _e("No se pudo guardar", "No se pudo registrar el lote"),
    },
    ("GET", "/productos/{id_producto}/lotes"): {
        404: _e("El producto no existe o no es tuyo", "Producto no encontrado")
    },
    ("GET", "/lotes/{id_stock}"): {404: _e(_NO_EXISTE, "Lote no encontrado")},
    ("PATCH", "/lotes/{id_stock}"): {
        404: _e(_NO_EXISTE, "Lote no encontrado"),
        409: _e("No se pudo guardar", "No se pudo actualizar el lote"),
    },
    ("DELETE", "/lotes/{id_stock}"): {
        404: _e(_NO_EXISTE, "Lote no encontrado"),
        409: _e(
            "El lote ya se usó en pedidos",
            'Este lote ya se asignó a pedidos y no se puede borrar. '
            'Déjalo en 0 con PATCH /lotes/{id} y {"stock": 0}',
        ),
    },
    ("POST", "/pedidos"): {
        400: _e(
            "Productos inválidos o monto demasiado pequeño",
            "Uno o más productos no existen, están desactivados o no son de este distribuidor",
            "El monto del pedido es demasiado pequeño",
        ),
        404: _e("El distribuidor no existe", "Distribuidor no encontrado"),
    },
    ("GET", "/pedidos/{id_pedido}"): {404: _e(_NO_EXISTE, "Pedido no encontrado")},
    ("POST", "/pedidos/{id_pedido}/cancelar"): {
        404: _e(_NO_EXISTE, "Pedido no encontrado"),
        409: _e(
            "El pedido ya no se puede cancelar",
            "El pedido ya va en ruta y no admite cancelación",
            "El pedido ya fue entregado",
            "El pedido ya está cancelado",
            "El pedido ya está en preparación: si lo cancelas, el anticipo de $500.00 no se te "
            "reembolsará. Para continuar, confirma que aceptas perderlo (acepto_retencion: true).",
        ),
    },
    ("POST", "/pedidos/{id_pedido}/anticipo/comprobante"): {
        404: _e(_NO_EXISTE, "Pedido no encontrado"),
        409: _e(
            "El pedido no está esperando comprobante",
            "Ya enviaste un comprobante; espera a que el proveedor lo valide",
            "El pedido está cancelado",
            "El anticipo de este pedido ya fue confirmado",
        ),
    },
    ("POST", "/pedidos/{id_pedido}/anticipo/validar"): {
        404: _e(_NO_EXISTE, "Pedido no encontrado"),
        409: _e("No hay anticipo por validar", _SIN_ANTICIPO_VALIDABLE),
    },
    ("POST", "/pedidos/{id_pedido}/anticipo/rechazar"): {
        404: _e(_NO_EXISTE, "Pedido no encontrado"),
        409: _e("No hay anticipo por validar", _SIN_ANTICIPO_VALIDABLE),
    },
    ("POST", "/pedidos/{id_pedido}/liquidacion"): {
        404: _e(_NO_EXISTE, "Pedido no encontrado"),
        409: _e(
            "El saldo no se puede cobrar todavía, o ya se cobró",
            "El saldo se cobra con el pedido ya en preparación, en ruta o entregado",
            "El pago en efectivo se registra cuando el pedido va en ruta o ya se entregó; "
            "antes solo se puede liquidar por transferencia",
            "El anticipo de este pedido no está confirmado",
            "Este pedido ya está liquidado: no hay saldo pendiente",
        ),
    },
    ("POST", "/pedidos/{id_pedido}/reembolso"): {
        404: _e(_NO_EXISTE, "Pedido no encontrado"),
        409: _e(
            "No hay pagos por reembolsar, o ya se reembolsaron",
            "Este pedido no tiene pagos por reembolsar",
            "El reembolso de este pedido ya se registró",
        ),
    },
}

ERRORES.update(
    {
        ("POST", "/pedidos/manual"): {
            400: _e(
                "Productos inválidos o monto demasiado pequeño",
                "Uno o más productos no existen, están desactivados o no son de este distribuidor",
                "El monto del pedido es demasiado pequeño",
            ),
            404: _e("No hay un cliente con ese correo", "No hay un cliente registrado con ese correo"),
        },
        ("POST", "/pedidos/manual-cobro-unico"): {
            400: _e(
                "Productos inválidos o monto demasiado pequeño",
                "Uno o más productos no existen, están desactivados o no son de este distribuidor",
                "El monto del pedido es demasiado pequeño",
            ),
            404: _e("No hay un cliente con ese correo", "No hay un cliente registrado con ese correo"),
            409: _e(
                "No alcanza el stock (no se descontó nada)",
                "Stock insuficiente de «Croissant Mantequilla»: disponible 30, pedido 31",
            ),
        },
        ("POST", "/pedidos/{id_pedido}/completar-armado"): {
            404: _e(_NO_EXISTE, "Pedido no encontrado"),
            409: _e(
                "No alcanza el stock (no se descontó nada) o el pedido no está en preparación",
                "Stock insuficiente de «Croissant Mantequilla»: disponible 30, pedido 31",
                "El pedido no está en preparación",
                "El pedido todavía no tiene el anticipo confirmado",
                "El pedido ya va en ruta",
                "El pedido ya fue entregado",
                "El pedido está cancelado",
            ),
        },
        ("POST", "/pedidos/{id_pedido}/confirmar-entrega"): {
            404: _e(_NO_EXISTE, "Pedido no encontrado"),
            409: _e(
                "No alcanza el stock (entrega en mostrador) o el pedido no está listo para entregarse",
                "Stock insuficiente de «Croissant Mantequilla»: disponible 30, pedido 31",
                "El pedido no está listo para entregarse",
                "El pedido todavía no tiene el anticipo confirmado",
                "El pedido ya fue entregado",
                "El pedido está cancelado",
            ),
        },
        ("POST", "/pedidos/{id_pedido}/cancelar-proveedor"): {
            404: _e(_NO_EXISTE, "Pedido no encontrado"),
            409: _e(
                "El pedido ya no se puede cancelar",
                "El pedido ya va en ruta y no admite cancelación",
                "El pedido ya fue entregado",
                "El pedido ya está cancelado",
            ),
        },
    }
)

# ---------------------------------------------------------------- tipos y descripciones de campos

CAMPOS_ENUM: dict[str, dict[str, list[str]]] = {
    "PedidoOut": {
        "estatus": ["PENDIENTE", "POR_VALIDAR", "EN_PROCESO", "EN_ENVIO", "ENTREGADO", "CANCELADO"],
    },
    "PagoOut": {
        "estado": ["PENDIENTE", "POR_VALIDAR", "CONFIRMADO", "RECHAZADO", "ANULADO"],
        "metodo": ["TRANSFERENCIA", "EFECTIVO"],
    },
}

DESCRIPCIONES: dict[str, dict[str, str]] = {
    "PedidoOut": {
        "folio": "Código corto para mostrar. Se deriva del id; no se guarda ni se puede editar.",
        "estatus": "Etapa del pedido. Ver el flujo en la descripción general de la API.",
        "paso": "Número del stepper (1 a 4). null si está cancelado.",
        "lineas": "Productos del pedido, con el precio que tenían al momento de comprar.",
        "pagos": "ANTICIPO primero y FINAL después. No hay FINAL si el anticipo es del 100 %.",
        "anticipo_pagado": "true cuando el distribuidor ya confirmó el anticipo.",
        "saldo_restante": "Lo que falta por cobrar contra entrega. 0 si no hay saldo o está cancelado.",
        "monto_cobrado": "Suma de los pagos ya confirmados.",
        "estado_cobro": "Resumen del dinero del pedido, para las etiquetas de cobranza.",
        "cancelable_por_cliente": "true si el cliente todavía puede cancelar (aún no va en ruta).",
        "acciones": "Qué botones habilitar según el estado. La API valida el rol de quien ejecuta cada acción.",
        "reembolso_pendiente": "true si se canceló con pagos confirmados y falta devolverlos.",
        "anticipo_retenido": "true si el cliente canceló con el pedido en preparación: el anticipo no se reembolsa.",
        "monto_retenido": "Anticipo que se queda el distribuidor en ese caso.",
        "monto_por_reembolsar": "Lo cobrado de un pedido cancelado que aún no se devuelve.",
    },
    "PagoOut": {
        "referencia": "Concepto que el cliente debe poner en la transferencia.",
        "motivo_rechazo": "Solo si el comprobante fue rechazado.",
    },
    "LoteOut": {
        "codigo_lote": "Código corto para mostrar. Se deriva del id; no se guarda.",
        "por_agotarse": "true si quedan pocas unidades (umbral configurable en el servidor).",
        "cantidad_inicial": "Calculada: unidades disponibles más las que están en pedidos no cancelados.",
        "porcentaje_disponible": "Disponibles entre cantidad_inicial, de 0 a 100. Para la barra del lote.",
    },
    "LineaPedido": {
        "descripcion_producto": "Descripción del catálogo; sirve de subtítulo bajo el nombre del producto.",
    },
    "ProductoDeLote": {
        "descripcion_producto": "Descripción del catálogo; sirve de subtítulo bajo el nombre del producto.",
    },
    "PerfilOut": {
        "nombre": "Lo que muestra la cabecera: el encargado si eres distribuidor, el nombre del negocio si eres cliente.",
        "negocio": "Nombre de la marca (distribuidor) o de la cafetería (cliente).",
        "imagen_url": "Logo o foto que se envió al registrarse (opcional). null si no hay.",
        "distribuidor": "Solo para el rol distribuidor: dirección, datos bancarios y porcentaje de anticipo.",
    },
    "DistribuidorOut": {
        "porcentaje_anticipo": "Porcentaje del total que se paga como anticipo. Úsalo para mostrar el anticipo en el carrito antes de confirmar.",
        "direccion_local": "Dirección del local del distribuidor (por ejemplo, para el \"(Centro)\" junto a su nombre).",
    },
    "ProductoPublicoStock": {
        "stock_disponible": "Unidades en lotes sin vencer. Solo informativo: los pedidos son por encargo y no se limitan por este número.",
    },
    "ProductoDuenoStock": {
        "stock_disponible": "Unidades en lotes sin vencer.",
    },
    "ConteosCatalogo": {
        "todos": "Total de productos (respeta la búsqueda q).",
        "por_unidad": "Productos por unidad (PZ, KG, L) para las pestañas. No depende del filtro de unidad ni de categoría.",
        "por_categoria": "Productos por categoría para las pestañas. No depende del filtro de unidad ni de categoría.",
    },
    "ResumenMisPedidos": {
        "saldo_por_liquidar": "Saldo pendiente de los pedidos que van en ruta.",
    },
}


# ---------------------------------------------------------------- ejemplos


def _ejemplos() -> dict[type, dict]:
    futuro = datetime.now(UTC) + timedelta(days=3)
    fecha = futuro.strftime("%Y-%m-%dT%H:%M:%SZ")
    cliente = "3f2b8c1e-6a4d-4e55-9a31-0c1d2e3f4a5b"
    dist = "9b1d7f20-52c3-4a8e-8d6f-1e2a3b4c5d6e"
    pedido = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
    comprobante = "https://ejemplo.com/comprobantes/transferencia-0516.png"
    return {
        LoginIn: {"correo": "gerencia@cacaoygrano.com", "contrasena": "MiClave2026"},
        TokenOut: {
            "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
            "token_type": "bearer",
            "rol": "cliente",
        },
        RegistroCliente: {
            "nombre": "Cafetería Cacao & Grano",
            "correo": "gerencia@cacaoygrano.com",
            "contrasena": "MiClave2026",
            "telefono": "9611234567",
            "imagen_url": "https://ejemplo.com/img/cacao-y-grano.jpg",
        },
        RegistroDistribuidor: {
            "nombre_marca": "La Madrileña",
            "nombre_encargado": "Laura Montes",
            "correo": "ventas@lamadrilena.com",
            "contrasena": "MiClave2026",
            "telefono": "9617654321",
            "direccion_local": "Av. Central 123, Centro, Tuxtla Gutiérrez",
            "terminos_condiciones": True,
            "porcentaje_anticipo": 50,
            "imagen_url": "https://ejemplo.com/img/la-madrilena.jpg",
        },
        DatosBancariosIn: {
            "banco": "BBVA",
            "titular": "Laura Montes Pérez",
            "clabe": "012345678901234567",
        },
        ProductoCreate: {
            "nombre": "Croissant Mantequilla Especial",
            "unidad_medida": "PZ",
            "tamano": "GRANDE",
            "precio_unitario": 28.0,
            "categoria": "Pasteles",
            "descripcion_producto": "Hojaldrado tradicional con 36 capas.",
            "imagen_url": "https://ejemplo.com/img/croissant.jpg",
        },
        LoteCreate: {
            "id_producto": "5d0a8b7e-1c2f-4b3a-9e4d-6f7a8b9c0d1e",
            "stock": 180,
            "caducidad": fecha,
        },
        PedidoCreate: {
            "id_distribuidor": dist,
            "direccion_entrega": "Av. Álvaro Obregón 160, Col. Roma Norte, CDMX",
            "items": [
                {"id_producto": "5d0a8b7e-1c2f-4b3a-9e4d-6f7a8b9c0d1e", "cantidad": 25},
                {"id_producto": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", "cantidad": 15},
            ],
        },
        CancelarIn: {"motivo": "Me equivoqué de sucursal"},
        CancelarProveedorIn: {"motivo": "Se terminó la masa del lote de hoy"},
        PedidoManualIn: {
            "correo_cliente": "gerencia@cacaoygrano.com",
            "direccion_entrega": "Av. Álvaro Obregón 160, Col. Roma Norte, CDMX",
            "items": [{"id_producto": "5d0a8b7e-1c2f-4b3a-9e4d-6f7a8b9c0d1e", "cantidad": 12}],
        },
        PedidoManualCobroUnicoIn: {
            "correo_cliente": "gerencia@cacaoygrano.com",
            "direccion_entrega": "Entrega en mostrador",
            "items": [{"id_producto": "5d0a8b7e-1c2f-4b3a-9e4d-6f7a8b9c0d1e", "cantidad": 12}],
            "metodo": "TRANSFERENCIA",
            "comprobante_url": comprobante,
        },
        ComprobanteIn: {"comprobante_url": comprobante},
        ValidarAnticipoIn: {"fecha_entrega_estimada": fecha},
        RechazarIn: {"motivo": "El monto transferido no coincide con el anticipo"},
        LiquidacionIn: {"metodo": "TRANSFERENCIA", "comprobante_url": comprobante},
        PedidoOut: {
            "id_pedido": pedido,
            "folio": "PED-7C9E6679",
            "estatus": "EN_PROCESO",
            "paso": 2,
            "cliente": {
                "id_cliente": cliente,
                "nombre": "Cafetería Cacao & Grano",
                "telefono": "9611234567",
            },
            "distribuidor": {
                "id_distribuidor": dist,
                "nombre_marca": "La Madrileña",
                "telefono": "9617654321",
                "banco": "BBVA",
                "titular": "Laura Montes Pérez",
                "clabe": "012345678901234567",
            },
            "direccion_entrega": "Av. Álvaro Obregón 160, Col. Roma Norte, CDMX",
            "fecha_realizacion": "2026-05-15T22:30:00Z",
            "fecha_entrega_estimada": "2026-05-17T15:00:00Z",
            "fecha_entrega_real": None,
            "fecha_cancelacion": None,
            "cancelado_por": None,
            "motivo_cancelacion": None,
            "lineas": [
                {
                    "id_producto": "5d0a8b7e-1c2f-4b3a-9e4d-6f7a8b9c0d1e",
                    "nombre": "Croissant Mantequilla Especial",
                    "tamano": "GRANDE",
                    "unidad_medida": "PZ",
                    "descripcion_producto": "Hojaldrado tradicional con 36 capas.",
                    "imagen_url": "https://ejemplo.com/img/croissant.jpg",
                    "cantidad": 30,
                    "precio_unitario": 35.0,
                    "subtotal": 1050.0,
                },
                {
                    "id_producto": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
                    "nombre": "Tartaleta de Frutos Rojos",
                    "tamano": "MEDIANO",
                    "unidad_medida": "PZ",
                    "descripcion_producto": "Pâte sablée crujiente con crema diplomática y frutos rojos.",
                    "imagen_url": "https://ejemplo.com/img/tartaleta.jpg",
                    "cantidad": 15,
                    "precio_unitario": 52.0,
                    "subtotal": 780.0,
                },
                {
                    "id_producto": "c0ffee00-1234-4abc-9def-0123456789ab",
                    "nombre": "Base Tres Leches",
                    "tamano": None,
                    "unidad_medida": "L",
                    "descripcion_producto": None,
                    "imagen_url": "https://ejemplo.com/img/tres-leches.jpg",
                    "cantidad": 10,
                    "precio_unitario": 53.5,
                    "subtotal": 535.0,
                },
            ],
            "total_unidades": 55,
            "total_productos": 2365.0,
            "pagos": [
                {
                    "id_pago": "11111111-2222-4333-8444-555555555555",
                    "tipo": "ANTICIPO",
                    "monto": 1182.5,
                    "estado": "CONFIRMADO",
                    "metodo": "TRANSFERENCIA",
                    "referencia": "SFY-7C9E6679-A",
                    "comprobante_url": comprobante,
                    "motivo_rechazo": None,
                    "fecha_creacion": "2026-05-15T22:30:00Z",
                    "fecha_comprobante": "2026-05-15T22:45:00Z",
                    "fecha_validacion": "2026-05-16T01:10:00Z",
                    "fecha_reembolso": None,
                    "comprobante_reembolso_url": None,
                },
                {
                    "id_pago": "66666666-7777-4888-9999-000000000000",
                    "tipo": "FINAL",
                    "monto": 1182.5,
                    "estado": "PENDIENTE",
                    "metodo": "TRANSFERENCIA",
                    "referencia": "SFY-7C9E6679-F",
                    "comprobante_url": None,
                    "motivo_rechazo": None,
                    "fecha_creacion": "2026-05-15T22:30:00Z",
                    "fecha_comprobante": None,
                    "fecha_validacion": None,
                    "fecha_reembolso": None,
                    "comprobante_reembolso_url": None,
                },
            ],
            "anticipo_pagado": True,
            "saldo_restante": 1182.5,
            "cancelable_por_cliente": True,
            "reembolso_pendiente": False,
            "anticipo_retenido": False,
            "monto_retenido": 0,
            "monto_por_reembolsar": 0,
            "monto_cobrado": 1182.5,
            "estado_cobro": "PENDIENTE_LIQUIDAR",
            "acciones": {
                "subir_comprobante": False,
                "cancelar_cliente": True,
                "cancelar_retiene_anticipo": True,
                "validar_anticipo": False,
                "rechazar_anticipo": False,
                "completar_armado": True,
                "confirmar_entrega": False,
                "cancelar_proveedor": True,
                "registrar_liquidacion": True,
                "liquidar_en_efectivo": False,
                "registrar_reembolso": False,
            },
        },
    }


# ---------------------------------------------------------------- armado del esquema


def _recorrer(dep, acumulado: set) -> None:
    acumulado.add(dep.call)
    for sub in dep.dependencies:
        _recorrer(sub, acumulado)


def _rutas_api(app: FastAPI):
    """Genera (ruta completa, métodos, dependant) de cada endpoint, con o sin routers anidados."""
    rutas = iter_route_contexts(app.routes) if iter_route_contexts else app.routes
    for ruta in rutas:
        dependant = getattr(ruta, "dependant", None)
        path = getattr(ruta, "path", None)
        metodos = getattr(ruta, "methods", None)
        if dependant is not None and path and metodos:
            yield path, metodos, dependant


def _requisitos(app: FastAPI) -> dict[tuple[str, str], dict]:
    """Para cada endpoint: ¿qué rol exige? Se lee de las dependencias reales de la ruta."""
    resultado = {}
    for path, metodos, dependant in _rutas_api(app):
        llamadas: set = set()
        _recorrer(dependant, llamadas)
        rol = (
            "cliente"
            if require_cliente in llamadas
            else "distribuidor"
            if require_distribuidor in llamadas
            else None
        )
        info = {"token": get_current_user in llamadas, "rol": rol}
        for metodo in metodos:
            resultado[(metodo, path)] = info
    return resultado


def _respuesta(descripcion: str, mensajes: list[str], modelo: str = "ErrorOut", campo: str = "detail"):
    return {
        "description": descripcion,
        "content": {
            "application/json": {
                "schema": {"$ref": f"#/components/schemas/{modelo}"},
                "examples": {
                    f"ejemplo_{i}": {"summary": m[:70], "value": {campo: m}}
                    for i, m in enumerate(mensajes, start=1)
                },
            }
        },
    }


def _nota(info: dict) -> str:
    if info.get("rol"):
        return f"**Requiere:** token de **{info['rol']}**."
    if info.get("token"):
        if info.get("detectado"):  # se leyeron las dependencias y no exige un rol en particular
            return "**Requiere:** token (cliente o distribuidor)."
        return "**Requiere:** token."
    return "**Público:** no requiere token."


def _enriquecer(app: FastAPI, schema: dict) -> None:
    comps = schema.setdefault("components", {}).setdefault("schemas", {})
    comps["ErrorOut"] = {
        "title": "ErrorOut",
        "type": "object",
        "required": ["detail"],
        "properties": {"detail": {"type": "string", "title": "Detail"}},
        "description": "Error de negocio. `detail` es un mensaje en español listo para mostrar.",
    }
    comps["LimiteOut"] = {
        "title": "LimiteOut",
        "type": "object",
        "required": ["error"],
        "properties": {"error": {"type": "string", "title": "Error"}},
        "description": "Se superó el límite de peticiones. Espera un momento y reintenta.",
    }

    requisitos = _requisitos(app)
    if not requisitos:
        log.warning("No se pudieron leer las rutas de la app: /docs no mostrará el rol de cada endpoint")
    for ruta, operaciones in schema.get("paths", {}).items():
        for metodo, op in operaciones.items():
            if metodo not in _METODOS:
                continue
            clave = (metodo.upper(), ruta)
            detectado = requisitos.get(clave, {})
            # el token se sabe por el esquema (siempre fiable); el rol, por las dependencias
            info = {
                "token": bool(op.get("security")) or detectado.get("token", False),
                "rol": detectado.get("rol"),
                "detectado": bool(detectado),
            }
            op["description"] = _nota(info) + "\n\n" + op.get("description", "")
            resp = op.setdefault("responses", {})
            if info.get("token"):
                resp["401"] = _respuesta(
                    "Falta el token, es inválido o ya expiró",
                    ["Falta el token de acceso", "Token inválido o expirado"],
                )
            if info.get("rol"):
                resp["403"] = _respuesta(
                    f"Tu token no es de {info['rol']}",
                    [f"Solo los {_PLURAL[info['rol']]} pueden hacer esto"],
                )
            for codigo, (descripcion, mensajes) in ERRORES.get(clave, {}).items():
                resp[str(codigo)] = _respuesta(descripcion, mensajes)
            if ruta != "/health":
                resp["429"] = _respuesta(
                    "Demasiadas peticiones (límite por IP)",
                    ["Rate limit exceeded: 5 per 1 minute"],
                    modelo="LimiteOut",
                    campo="error",
                )

    # Ejemplos: solo se muestran si siguen siendo válidos contra el modelo real
    for modelo, ejemplo in _ejemplos().items():
        try:
            modelo.model_validate(ejemplo)
        except Exception as exc:
            log.warning("Ejemplo de %s desactualizado, se omite en /docs: %s", modelo.__name__, exc)
            continue
        for nombre, esquema in comps.items():
            if nombre == modelo.__name__ or nombre.startswith(modelo.__name__ + "-"):
                esquema["examples"] = [ejemplo]

    for modelo, campos in CAMPOS_ENUM.items():
        for nombre, esquema in comps.items():
            if nombre == modelo or nombre.startswith(modelo + "-"):
                for campo, valores in campos.items():
                    if campo in esquema.get("properties", {}):
                        esquema["properties"][campo]["enum"] = valores

    for modelo, campos in DESCRIPCIONES.items():
        for nombre, esquema in comps.items():
            if nombre == modelo or nombre.startswith(modelo + "-"):
                for campo, texto in campos.items():
                    if campo in esquema.get("properties", {}):
                        esquema["properties"][campo]["description"] = texto


def instalar_openapi(app: FastAPI) -> None:
    """Enriquece el esquema la primera vez que se pide (cuando ya están todas las rutas)."""
    original = app.openapi

    def openapi():
        if getattr(app.state, "openapi_enriquecido", False):
            return app.openapi_schema
        schema = original()
        _enriquecer(app, schema)
        app.state.openapi_enriquecido = True
        return schema

    app.openapi = openapi
