"""PBI-36: read service settings from environment variables or a .env file.

No host, password or URL is written in source code. Each person copies
.env.example to .env (ignored by Git) and fills in real values. A real
environment variable (e.g. set on Elastic Beanstalk) wins over the .env file.

Check your settings without showing the password:
    python -m src.config
Also test the RDS connection:
    python -m src.config --ping
"""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = ["RDS_HOST", "RDS_PORT", "RDS_USER", "RDS_PASSWORD", "RDS_DB"]


class ConfigError(ValueError):
    """A setting is missing or invalid. The message never contains a password."""


@dataclass(frozen=True)
class Settings:
    rds_host: str
    rds_port: int
    rds_user: str
    rds_password: str
    rds_db: str
    mlflow_tracking_uri: str | None = None
    mlflow_artifact_location: str | None = None

    def __repr__(self):
        return (f"Settings(rds_host={self.rds_host!r}, rds_port={self.rds_port}, "
                f"rds_user={self.rds_user!r}, rds_password='***', rds_db={self.rds_db!r}, "
                f"mlflow_tracking_uri={self.mlflow_tracking_uri!r}, "
                f"mlflow_artifact_location={self.mlflow_artifact_location!r})")

    __str__ = __repr__

    def rds_url(self):
        """SQLAlchemy URL for the RDS. Special characters in the password are escaped."""
        return URL.create("mysql+pymysql", username=self.rds_user, password=self.rds_password,
                          host=self.rds_host, port=self.rds_port, database=self.rds_db)

    def require_mlflow(self):
        """Return the MLflow tracking URI, or stop with a clear message if it is not set."""
        if not self.mlflow_tracking_uri:
            raise ConfigError("Missing setting: MLFLOW_TRACKING_URI (see .env.example)")
        return self.mlflow_tracking_uri


def load_settings(env_file=None):
    """Load settings from the environment, after reading .env if it exists."""
    load_dotenv(env_file or ROOT / ".env", override=False)
    values = {name: (os.getenv(name) or "").strip() for name in REQUIRED}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(f"Missing setting(s): {', '.join(missing)} "
                          "(copy .env.example to .env and fill them in)")
    try:
        port = int(values["RDS_PORT"])
    except ValueError:
        raise ConfigError("RDS_PORT must be a whole number, e.g. 3306") from None
    if not 0 < port < 65536:
        raise ConfigError("RDS_PORT must be between 1 and 65535")
    return Settings(
        rds_host=values["RDS_HOST"],
        rds_port=port,
        rds_user=values["RDS_USER"],
        rds_password=values["RDS_PASSWORD"],
        rds_db=values["RDS_DB"],
        mlflow_tracking_uri=(os.getenv("MLFLOW_TRACKING_URI") or "").strip() or None,
        mlflow_artifact_location=(os.getenv("MLFLOW_ARTIFACT_LOCATION") or "").strip() or None,
    )


def ping(settings):
    """Connect once and return (version, schema, user). Errors never include the password."""
    from sqlalchemy import create_engine, text
    engine = create_engine(settings.rds_url(), connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as connection:
            return tuple(connection.execute(
                text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one())
    finally:
        engine.dispose()


if __name__ == "__main__":
    import sys
    try:
        settings = load_settings()
        print(settings)
        if "--ping" in sys.argv:
            version, schema, user = ping(settings)
            print(f"Connected: MySQL {version}, schema {schema}, user {user}")
    except ConfigError as error:
        raise SystemExit(f"Config error: {error}")
    except Exception as error:     # connection problems: show the type and reason only
        reason = str(error).replace(settings.rds_password, "***").splitlines()[0]
        raise SystemExit(f"Connection failed ({type(error).__name__}): {reason}")
