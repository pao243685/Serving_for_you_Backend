from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    allowed_origins: str = ""
    rate_limit_default: str = "100/minute"
    rate_limit_auth: str = "5/minute"
    redis_url: str = ""
    # Lotes: umbrales para las pestañas "Caducidad crítica" y "Por agotarse"
    lote_critico_horas: int = 48
    lote_bajo_stock: int = 10
    # Para "liquidaciones de hoy" en cobranza: horas de diferencia con UTC (México: -6)
    zona_horaria_horas: int = -6
    # /docs, /redoc y /openapi.json. Pon DOCS_ENABLED=false para ocultarlos en producción
    docs_enabled: bool = True
    # Imágenes: bucket de S3 donde se guardan (vacío = subida desactivada). Las credenciales
    # salen del rol de la EC2 (LabInstanceProfile); no se guardan llaves en el servidor.
    s3_imagenes_bucket: str = ""
    aws_region: str = "us-east-1"
    imagen_max_mb: int = 5
    # Los comprobantes de pago son privados: se entregan con un enlace firmado que vence
    comprobante_url_minutos: int = 60

    @property
    def origins_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()]


settings = Settings()
