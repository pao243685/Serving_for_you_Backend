# Serving for you · Backend

API de **FastAPI** de la plataforma *Serving for you*. Este repo incluye todo lo necesario
para desplegarla en **AWS EC2** con **GitHub Actions + Docker Hub**.

La **base de datos** (PostgreSQL) vive en su propio repositorio:
**[Derek-Ortiz/serving-f-u](https://github.com/Derek-Ortiz/serving-f-u)** (esquema, migraciones,
respaldos y despliegue). Este backend solo se conecta a ella.

```
.
├── .github/workflows/ci-cd.yml   # CI + CD (lint, seguridad, BD, imagen, deploy SSH)
├── app/                          # código FastAPI (api, core, models, schemas, services)
├── deploy/
│   ├── docker-compose.prod.yml  # se copia a /opt/sfy/docker-compose.yml en la EC2
│   ├── deploy.sh                # deploy con reversión automática (lo llama el CI)
│   ├── setup-ec2.sh             # prepara la EC2 (Docker, cron, AWS CLI) — una vez
│   └── env.example              # plantilla de /opt/sfy/.env
├── infra/                       # crear-infra.sh (AWS CLI) + user-data de cada EC2
├── tests/test_bd.py             # prueba de humo contra la base real (la crea el repo de la BD)
├── Dockerfile · .dockerignore
├── ruff.toml                    # política de lint (la misma que corre el CI)
└── requirements.txt
```

## Correr en local

```bash
python -m venv .venv && . .venv/Scripts/activate     # en Windows
pip install -r requirements.txt
cp .env.example .env                                 # llena DATABASE_URL y JWT_SECRET
uvicorn app.main:app --reload
# Health check:  http://127.0.0.1:8000/health  ->  {"status":"ok"}
```

## Validaciones del CI (pull requests y `develop`)

| Paso | Herramienta |
|---|---|
| Lint | `ruff check app` (configurado en `ruff.toml`) |
| Seguridad del código | `bandit -q -r app -ll` |
| Dependencias vulnerables | `pip-audit -r requirements.txt` |
| Secretos en el repo/historial | `gitleaks detect` |
| Base de datos | descarga el repo de la BD y crea la base con su `deploy/migrar.sh` (Postgres 16) |
| Pruebas | `pytest` contra esa base, conectado como `app_backend` (`tests/test_bd.py`) |
| Pruebas unitarias | `pytest` (código de salida 5 = sin pruebas, se permite) |
| Imagen Docker | `docker build` + `trivy` (vulnerabilidades CRITICAL) |
| Publicar | Docker Hub (`$DOCKERHUB_USER/sfy-backend:<sha>` y `:<rama>`) — en `develop` y `main` |
| Desplegar | SSH con salto por la EC2 del front → EC2 B — automático en `develop`, con aprobación en `main` |

Comandos para correr las mismas validaciones a mano:

```bash
ruff check app
bandit -q -r app -ll
pip-audit -r requirements.txt
pytest -q                       # 5 = sin pruebas todavía
docker build -t sfy-backend:ci .
```

## Despliegue en AWS

Arquitectura: **GitHub Actions → Docker Hub → EC2 A (Caddy + frontend, pública) →
EC2 B (backend + Postgres, sólo red privada)**. La EC2 B **no acepta nada de Internet**:
el deploy entra con `ProxyJump` por la EC2 A. Los dos dominios (DuckDNS) apuntan a la
IP elástica de la EC2 A y Caddy decide por nombre:

| Dominio | Qué sirve |
|---|---|
| `https://serving-for-u.duckdns.org` | el frontend; `/api/*` → backend (sin el prefijo) |
| `https://serving-for-u-back.duckdns.org` | la API directo (`/docs`, `/health`, endpoints) |

Así la EC2 B nunca queda expuesta: la API tiene su propio dominio pero entra por el mismo Caddy.

| Rama | Qué pasa en cada push |
|---|---|
| `develop` | CI → imagen `sfy-backend:<sha>` y `:develop` en Docker Hub → **despliegue automático** en la EC2 B (environment `develop`) |
| `main` | CI → imagen `:<sha>`, `:main` y `:latest` → despliegue **con aprobación** (environment `production`) |
| Pull request | Solo CI |

Si `/health` no responde tras desplegar, `deploy.sh` vuelve a la versión anterior y el job falla.

### 1. Crear la infraestructura (una vez)

En la terminal del **AWS Academy Learner Lab** (ya trae credenciales):

```bash
curl -fsSL https://raw.githubusercontent.com/pao243685/Serving_for_you_Backend/develop/infra/crear-infra.sh | bash
```

Crea los grupos `sfy-front-sg` y `sfy-back-sg`, la IP elástica, el bucket privado de respaldos y las dos EC2
(Ubuntu 24.04, `t3.small`, `LabInstanceProfile`, llave `vockey`). Cada EC2 se configura sola
con su *user-data* (`infra/user-data-*.sh`): Docker, `/opt/sfy/.env` con contraseñas generadas
**en la propia instancia**, cron de respaldos a S3 (B) y `fail2ban` (A). Al final imprime
los valores para GitHub. Mientras no exista el pipeline del frontend, la EC2 A corre un
Caddy provisional con el mismo `Caddyfile` (HTTPS + `/api` → backend).

### 2. Secretos y variables de GitHub (Settings → Secrets and variables → Actions)

| Nombre | Tipo | Valor |
|---|---|---|
| `DOCKERHUB_USERNAME` | **Variable** (o secreto) | tu usuario de Docker Hub |
| `DOCKERHUB_TOKEN` | Secreto | token de Docker Hub con permisos *Read, Write, Delete* |
| `EC2_SSH_KEY` | Secreto | `labsuser.pem` completo (Learner Lab → AWS Details → Download PEM) |
| `EC2_FRONT_HOST` | Secreto | IP elástica de la EC2 A (la imprime `crear-infra.sh`) |
| `EC2_BACK_PRIVATE_IP` | Secreto | IP privada de la EC2 B (la imprime `crear-infra.sh`) |

### 3. Desplegar

Haz push a `develop` (o *Actions → CI/CD backend → Run workflow* sobre `develop`).
Verifica: `https://serving-for-u-back.duckdns.org/health` → `{"status":"ok"}`,
la documentación en `https://serving-for-u-back.duckdns.org/docs` y el sitio en
`https://serving-for-u.duckdns.org`.

### Dominios (DuckDNS)

En [duckdns.org](https://www.duckdns.org) los subdominios `serving-for-u` y
`serving-for-u-back` apuntan a la IP elástica de la EC2 A. La IP elástica no cambia al
reiniciar el lab, así que no hace falta actualizarlos. Si se crea otra IP elástica,
actualiza ambos en DuckDNS y `SITE_ADDRESS`/`API_ADDRESS` (EC2 A) y `ALLOWED_ORIGINS` (EC2 B).

### Base de datos

La despliega su propio repositorio ([serving-f-u](https://github.com/Derek-Ortiz/serving-f-u)) en la misma
EC2 del backend, como el contenedor **`sfy-db`** dentro de la red Docker **`sfy-red`**:

```
EC2 B
├── /opt/sfy-db  (repo de la BD)  sfy-db (postgres:16) · sin puerto publicado · migraciones · respaldos
└── /opt/sfy     (este repo)      backend → postgresql+psycopg://app_backend@sfy-db:5432/serving
```

- Las contraseñas (`POSTGRES_PASSWORD`, `APP_BACKEND_PASSWORD`) están en `/opt/sfy/.env` y las usan los
  dos repos.
- **Orden:** la base se despliega antes que el backend. `deploy.sh` se detiene si `sfy-db` no está corriendo.
- Los respaldos horarios a S3 los hace el repo de la BD (`/opt/sfy-db/backup.sh`).

### Imágenes (S3)

Las imágenes de productos, la foto o logo del perfil y los comprobantes de pago se guardan en el bucket
**`sfy-imagenes-278744752123`**. La base solo guarda la URL.

| Endpoint | Qué hace |
|---|---|
| `POST /imagenes` (multipart: `tipo`, `archivo`) | Sube el archivo y devuelve `{"url": ...}` para mandarla en `imagen_url` o `comprobante_url` |
| `PUT /me/imagen` (multipart: `archivo`) | Sube la foto o logo de quien tiene la sesión y la guarda en su perfil |
| `POST /auth/registro/cliente` y `/auth/registro/distribuidor` (form-data) | Registro con el archivo `imagen` opcional: se sube a `perfiles/` y se guarda como `imagen_url`. También aceptan JSON, sin archivo |

| Tipo | Carpeta en S3 | Formatos | Acceso |
|---|---|---|---|
| `producto` (solo distribuidor) | `productos/` | JPG, PNG, WebP | Público (catálogo) |
| `perfil` | `perfiles/` | JPG, PNG, WebP | Público (cabecera) |
| `comprobante` | `comprobantes/` | JPG, PNG, PDF | Privado: la API lo devuelve con un enlace firmado que vence en 60 min |

- Máximo 5 MB (`IMAGEN_MAX_MB`). El formato se revisa por el contenido del archivo, no por su extensión.
- El backend sube con el rol de la EC2 (`LabInstanceProfile`): no hay llaves de AWS en el servidor. Para que
  el contenedor pueda usar ese rol, la instancia tiene `http-put-response-hop-limit = 2` en sus metadatos.
- Se activa con `S3_IMAGENES_BUCKET` en `/opt/sfy/.env`; vacío = subida desactivada (responde 503).

## Operación

```bash
cd /opt/sfy
docker compose ps                      # backend "Up (healthy)"
docker compose logs -f --tail=100 backend
docker ps --filter name=sfy-db         # la base (la administra el repo de la BD)
bash /opt/sfy-db/backup.sh             # respaldo manual a S3
```

Después de cada sesión del lab basta con **Start Lab**: Docker y los contenedores
arrancan solos (`restart: unless-stopped`), la BD conserva sus datos y la IP elástica no cambia.
