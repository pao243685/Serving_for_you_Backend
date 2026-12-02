# Serving for You · Backend

[![CI/CD](https://github.com/pao243685/Serving_for_you_Backend/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/pao243685/Serving_for_you_Backend/actions/workflows/ci-cd.yml)

API REST de **Serving for You**, una plataforma web que conecta a distribuidores mayoristas de
repostería y panadería artesanal con las cafeterías a las que les venden. El distribuidor administra
su catálogo, sus lotes con fecha de caducidad, sus pedidos y sus cobros; la cafetería consulta el
catálogo, hace pedidos por encargo, paga un anticipo y da seguimiento hasta la entrega.

## Características

- Registro e inicio de sesión de **distribuidores** y **cafeterías** (el rol se infiere por el correo).
- Catálogo de productos y **lotes con caducidad**; el stock se toma primero de los lotes que caducan antes.
- **Pedidos por encargo**: se aceptan aunque no haya existencias; el stock se verifica y se descuenta
  cuando el pedido sale de preparación.
- Cobro dividido en **anticipo y saldo**, con comprobante, validación o rechazo, liquidación y reembolso.
- Ventas de mostrador (cobro único) y pedidos manuales capturados por el distribuidor.
- Imágenes de productos, perfil y comprobantes en **S3** (los comprobantes son privados).
- Aislamiento por usuario: cada cafetería y cada distribuidor solo ven lo suyo.
- Documentación interactiva en `/docs` (OpenAPI) con ejemplos y errores por endpoint.

## Tecnologías

| Capa | Tecnología |
|---|---|
| Lenguaje y API | Python 3.12, FastAPI, Uvicorn |
| Acceso a datos | SQLAlchemy 2, psycopg 3 |
| Validación y configuración | Pydantic, pydantic-settings |
| Seguridad | argon2-cffi (hash), PyJWT (HS256), slowapi (límite de peticiones) |
| Archivos | boto3 (S3), python-multipart |
| Base de datos | PostgreSQL 16 (repositorio aparte) |
| Despliegue | Docker, GitHub Actions, Docker Hub, AWS EC2 |

## Estructura del proyecto

```
.
├── app/
│   ├── api/            # routers, dependencias de rol y documentación OpenAPI (docs.py)
│   ├── core/           # configuración, base de datos, seguridad, límite de peticiones, errores
│   ├── models/         # modelos SQLAlchemy
│   ├── schemas/        # esquemas Pydantic de entrada y salida
│   ├── services/       # reglas de negocio (pedidos, pagos, lotes, imágenes…)
│   └── main.py         # aplicación FastAPI
├── tests/              # pruebas contra la base real (pytest)
├── deploy/             # docker-compose de producción, deploy.sh, setup-ec2.sh, env.example
├── infra/              # crear-infra.sh (AWS CLI) y user-data de cada EC2
├── .github/workflows/  # CI/CD
├── Dockerfile
├── requirements.txt
└── ruff.toml           # política de lint
```

## Requisitos previos

- Python 3.12 o superior.
- Una base PostgreSQL 16 con el esquema del proyecto (ver [Base de datos](#base-de-datos)).
- Opcional: Docker, para construir la imagen igual que el CI.

## Instalación y ejecución local

```bash
python -m venv .venv
. .venv/bin/activate            # en Windows: . .venv/Scripts/activate
pip install -r requirements.txt
cp .env.example .env            # llena DATABASE_URL y JWT_SECRET
uvicorn app.main:app --reload
```

Comprueba que responde: <http://127.0.0.1:8000/health> devuelve `{"status":"ok"}` y la documentación
queda en <http://127.0.0.1:8000/docs>.

## Variables de entorno

Se leen de `.env` (copia `.env.example`). Solo las dos primeras son obligatorias.

| Variable | Por defecto | Descripción |
|---|---|---|
| `DATABASE_URL` | — | Conexión, p. ej. `postgresql+psycopg://app_backend:***@host:5432/serving` |
| `JWT_SECRET` | — | Secreto para firmar tokens; genera uno largo con `openssl rand -hex 32` |
| `JWT_EXPIRE_MINUTES` | `60` | Vigencia del token |
| `ALLOWED_ORIGINS` | vacío | Orígenes permitidos (CORS), separados por coma |
| `RATE_LIMIT_DEFAULT` | `100/minute` | Límite general por IP |
| `RATE_LIMIT_AUTH` | `5/minute` | Límite de login y registros por IP |
| `REDIS_URL` | vacío | Almacén del límite de peticiones; sin él vive en la memoria del proceso |
| `DOCS_ENABLED` | `true` | Pon `false` en producción para ocultar `/docs`, `/redoc` y `/openapi.json` |
| `S3_IMAGENES_BUCKET` | vacío | Bucket de imágenes; vacío desactiva la subida |
| `AWS_REGION` | `us-east-1` | Región del bucket |
| `IMAGEN_MAX_MB` | `5` | Tamaño máximo por imagen |
| `COMPROBANTE_URL_MINUTOS` | `60` | Vigencia del enlace firmado de los comprobantes |
| `LOTE_CRITICO_HORAS` | `48` | Umbral de "caducidad crítica" |
| `LOTE_BAJO_STOCK` | `10` | Umbral de "por agotarse" |
| `ZONA_HORARIA_HORAS` | `-6` | Diferencia con UTC para "liquidaciones de hoy" |
| `FORWARDED_ALLOW_IPS` | `172.16.0.0/12` | Proxies de confianza para `X-Forwarded-For` (lo fija el Dockerfile) |

Las credenciales de AWS no se guardan: en producción salen del rol de la instancia EC2.

## Base de datos

El esquema, las migraciones y los respaldos viven en su propio repositorio:
**[Derek-Ortiz/serving-f-u](https://github.com/Derek-Ortiz/serving-f-u)**. Este backend solo se
conecta a esa base con el usuario `app_backend`, que solo tiene los permisos que necesita. Las
reglas críticas no dependen únicamente del código: la base rechaza estatus incoherentes con sus
fechas y pagos por transferencia sin comprobante, y el backend verifica el stock dentro de una
transacción con bloqueo de filas para evitar la sobreventa.

## API

Todas las rutas, con ejemplos y errores posibles, están en `/docs`. Son 38 operaciones:

| Grupo | Endpoints | Rol |
|---|---|---|
| Sesión | `POST /auth/login`, `POST /auth/registro/cliente`, `POST /auth/registro/distribuidor` | público |
| Perfil | `GET /me`, `PUT /me/imagen` | cualquier sesión |
| Datos bancarios | `POST` y `PUT /me/datos-bancarios` | distribuidor |
| Imágenes | `POST /imagenes` | cualquier sesión |
| Catálogo | `GET /distribuidores`, `GET /distribuidores/{id}/productos`, `GET /categorias` | cualquier sesión |
| Productos | `GET /mis-productos`, `POST /productos`, `PATCH` y `DELETE /productos/{id}`, `GET /productos/{id}/lotes` | distribuidor |
| Lotes | `GET` y `POST /lotes`, `GET`, `PATCH` y `DELETE /lotes/{id}` | distribuidor |
| Pedidos (cliente) | `POST /pedidos`, `GET /mis-pedidos`, `POST /pedidos/{id}/cancelar`, `POST /pedidos/{id}/anticipo/comprobante` | cliente |
| Pedidos (distribuidor) | `GET /pedidos`, `POST /pedidos/manual`, `POST /pedidos/manual-cobro-unico`, `.../completar-armado`, `.../confirmar-entrega`, `.../cancelar-proveedor` | distribuidor |
| Cobros | `GET /cobranza`, `.../anticipo/validar`, `.../anticipo/rechazar`, `.../liquidacion`, `.../reembolso` | distribuidor |
| Detalle | `GET /pedidos/{id}` | cualquier sesión |
| Estado | `GET /health` | público |

Las rutas protegidas esperan `Authorization: Bearer <token>`, que devuelve `POST /auth/login`.
Los errores usan códigos estándar: 401 sin sesión, 403 con el rol equivocado, 404 si el recurso es
de otro usuario, 409 por conflictos de negocio, 422 por entradas inválidas y 429 al pasar el límite.

## Flujo del pedido

```
PENDIENTE → POR_VALIDAR → EN_PROCESO → EN_ENVIO → ENTREGADO        (cualquiera hasta EN_PROCESO → CANCELADO)
```

1. La cafetería crea el pedido: se congelan los precios y se generan el anticipo y el saldo. **No se
   reserva stock.**
2. Envía el comprobante del anticipo (`POR_VALIDAR`); el distribuidor lo valida (`EN_PROCESO`, con
   fecha estimada de entrega) o lo rechaza con motivo (vuelve a `PENDIENTE`).
3. Al completar el armado (o entregar en mostrador desde `EN_PROCESO`) se verifica que los lotes
   vigentes cubran **todas** las líneas y se descuenta el stock en una sola transacción. Si falta algo
   responde 409 con los faltantes, no se descuenta nada y el pedido sigue en `EN_PROCESO`.
4. El saldo se liquida contra entrega (efectivo solo al entregar, o transferencia con comprobante).
5. Un pedido que ya salió a ruta no se puede cancelar. Si el anticipo ya estaba confirmado, la
   cancelación deja un reembolso pendiente hasta registrar su comprobante.

La venta directa (`/pedidos/manual-cobro-unico`) nace `ENTREGADO` con un solo pago y descuenta el
stock en ese momento.

## Seguridad

- Contraseñas con **Argon2**; el login tarda lo mismo exista o no el correo.
- **JWT** firmado con vigencia limitada; el rol sale del token y cada ruta lo exige.
- Aislamiento por usuario: acceder a un recurso ajeno responde 404.
- Texto de entrada con lista blanca de caracteres; las entradas peligrosas dan 422, nunca 500.
- Imágenes validadas por sus bytes reales (JPG, PNG, WebP), con tope de tamaño; no se admite SVG.
- Comprobantes de pago privados: se entregan con enlace firmado que vence.
- **Límite de peticiones** por IP con slowapi: 100/min por defecto y 5/min en login y registros.
  Detrás del proxy se usa `X-Forwarded-For`, y Uvicorn solo lo acepta de redes privadas
  (`FORWARDED_ALLOW_IPS`), así que un cliente no puede inventarse una IP para saltarse el límite.
- Secretos fuera del código (variables de entorno) y `gitleaks` en el CI.
- Contenedor sin root, IMDSv2 obligatorio y el puerto 8000 abierto solo al servidor del frontend.
- En producción define `DOCS_ENABLED=false` si no quieres exponer la documentación.

## Pruebas y calidad

```bash
ruff check app                  # lint
bandit -q -r app -ll            # seguridad del código
pip-audit -r requirements.txt   # dependencias vulnerables
pytest -q                       # pruebas contra la base real
docker build -t sfy-backend:ci .
```

Las pruebas de `tests/` necesitan `DATABASE_URL` apuntando a la base del proyecto, conectada como
`app_backend`: flujos completos de pedidos, reglas de cobro, validaciones de entrada, subida de
imágenes (con un S3 falso) y una prueba de humo de la conexión.

## Despliegue

`GitHub Actions → Docker Hub → AWS EC2`. En cada push a `develop` el CI corre lint, seguridad,
pruebas y escaneo de la imagen (Trivy), publica `sfy-backend:<sha>` y despliega por SSH en la EC2 del
backend; en `main` el despliegue pide aprobación. Si `/health` no responde tras desplegar,
`deploy/deploy.sh` regresa a la versión anterior.

Arquitectura: la EC2 A (pública) corre Caddy con HTTPS y el frontend; la EC2 B (privada) corre este
backend y PostgreSQL, y solo acepta tráfico de la EC2 A. La infraestructura se crea una vez con
`infra/crear-infra.sh` desde la terminal del AWS Academy Learner Lab; los pasos y los secretos de
GitHub necesarios están en los comentarios de `infra/` y `deploy/`.

## Equipo

Proyecto final de *Diseño, implementación e integración de una base de datos en la nube*,
Universidad Politécnica de Chiapas, Ingeniería en Tecnologías de la Información e Innovación Digital (7C).

- Paola Esmeralda Valencia Aguilar
- Mayte Jackellin Villanueva Velasco
- Derek Alejandro Ortíz Tovilla

Docente: Montserrat Viridiana Rámos López.
