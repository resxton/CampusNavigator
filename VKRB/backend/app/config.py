import os


class Settings:
    database_url: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://postgres:postgres@localhost:5432/vkrb",
    )

    minio_endpoint: str = os.getenv("MINIO_ENDPOINT", "localhost:9000")
    minio_access_key: str = os.getenv("MINIO_ACCESS_KEY", "")
    minio_secret_key: str = os.getenv("MINIO_SECRET_KEY", "")
    minio_bucket: str = os.getenv("MINIO_BUCKET", "plans")
    minio_secure: bool = os.getenv("MINIO_SECURE", "false").lower() in {"1", "true", "yes", "on"}
    # Endpoint for browsers (pre-signed URLs). In Docker, internal endpoint is `minio:9000`,
    # while the host browser must use `localhost:9000`.
    minio_public_endpoint: str = os.getenv("MINIO_PUBLIC_ENDPOINT", "")
    minio_public_secure: bool = os.getenv("MINIO_PUBLIC_SECURE", "").lower() in {"1", "true", "yes", "on"}
    # Срок presigned URL (только если MINIO_USE_PRESIGNED=true)
    minio_presign_expires_seconds: int = int(os.getenv("MINIO_PRESIGN_EXPIRES_SECONDS", "604800"))
    # true: приватный bucket — ссылки presigned; false (по умолчанию): публичный bucket — прямые URL
    minio_use_presigned: bool = os.getenv("MINIO_USE_PRESIGNED", "false").lower() in {"1", "true", "yes", "on"}

    def resolved_minio_public_endpoint(self) -> str:
        return self.minio_public_endpoint or self.minio_endpoint

    def resolved_minio_public_secure(self) -> bool:
        if self.minio_public_endpoint:
            return self.minio_public_secure
        return self.minio_secure

    @property
    def minio_public_base_url(self) -> str:
        """Базовый URL Minio для браузера, например http://localhost:9000"""
        explicit = os.getenv("MINIO_PUBLIC_BASE_URL", "").strip()
        if explicit:
            return explicit.rstrip("/")
        ep = self.resolved_minio_public_endpoint()
        scheme = "https" if self.resolved_minio_public_secure() else "http"
        return f"{scheme}://{ep}"

    jwt_secret_key: str = os.getenv("JWT_SECRET_KEY", "change-me-in-production")
    jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
    # 14 days — mobile app users doing offline routing (see NavigatorPrototype/OFFLINE.md)
    # may go a while between launches with connectivity to refresh; 1 day (the old default)
    # meant a session could die mid-trip with no way to silently renew it.
    jwt_access_token_expire_minutes: int = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", str(14 * 24 * 60)))

    # OpenRouteService (пешеходные уличные переходы, services/outdoor_paths.py). Только из env;
    # значение нигде не логируется и не попадает в репозиторий.
    ors_api_key: str = os.getenv("ORS_API_KEY", "").strip()
    ors_base_url: str = os.getenv("ORS_BASE_URL", "https://api.openrouteservice.org").rstrip("/")

    def validate_security(self) -> None:
        secret = self.jwt_secret_key
        if secret.strip() == "change-me-in-production" or len(secret.strip().encode("utf-8")) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be configured with at least 32 bytes; "
                "the default placeholder is forbidden. Generate one with: openssl rand -hex 32"
            )

    @classmethod
    def validate_minio(cls) -> None:
        if not cls.minio_access_key or not cls.minio_secret_key:
            raise RuntimeError("Minio credentials are missing (MINIO_ACCESS_KEY / MINIO_SECRET_KEY)")


settings = Settings()

