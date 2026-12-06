from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class DatabaseSettings(BaseSettings):
    """Validated PostgreSQL database configuration."""

    model_config = SettingsConfigDict(
        env_file=".env.postgres",
        env_file_encoding="utf-8",
        env_prefix="POSTGRES_",
        case_sensitive=False,
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    host: str = Field(
        default="127.0.0.1",
        min_length=1,
    )

    port: int = Field(
        default=5433,
        ge=1,
        le=65535,
    )

    db: str = Field(
        default="engops",
        min_length=1,
    )

    user: str = Field(
        default="engops",
        min_length=1,
    )

    password: SecretStr

    pool_size: int = Field(
        default=5,
        ge=1,
        le=50,
    )

    max_overflow: int = Field(
        default=10,
        ge=0,
        le=100,
    )

    pool_timeout: int = Field(
        default=30,
        ge=1,
        le=300,
    )

    pool_recycle: int = Field(
        default=1800,
        ge=1,
    )

    connect_timeout: int = Field(
        default=5,
        ge=1,
        le=60,
    )

    @field_validator("password")
    @classmethod
    def validate_password(
        cls,
        value: SecretStr,
    ) -> SecretStr:
        """Reject missing or placeholder database passwords."""

        password = value.get_secret_value()

        if not password.strip():
            raise ValueError("Database password must not be empty.")

        if password == "replace_with_a_secure_local_password":
            raise ValueError("Database password must not use the example placeholder.")

        return value

    @property
    def database_url(self) -> URL:
        """Construct a PostgreSQL connection URL safely."""

        return URL.create(
            drivername="postgresql+psycopg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.db,
        )
