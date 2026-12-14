from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

ROOT = Path(__file__).resolve().parents[3]

class Settings(BaseSettings):
    lan_host: str = ''
    # Extra hostnames (comma separated) allowed to open the app, e.g. a domain behind a reverse proxy.
    allowed_hosts: str = ''
    model_config = SettingsConfigDict(env_file=ROOT / '.env', extra='ignore')
    database_url: str = 'sqlite:///' + (ROOT / 'outputs/development.db').as_posix()
    api_port: int = 8001
    web_port: int = 3001
    api_key_elnusa: str = ''
    api_key_petrofin: str = ''
    google_routes_api_key: str = ''
    gps_interval: int = 60
    tracking_interval: int = 60
    eta_concurrency: int = Field(default=4,ge=1,le=16)
    siod_enabled: bool = True
    siod_interval: int = Field(default=600,ge=60)
    siod_host: str = '10.101.133.64'
    siod_port: int = Field(default=6070,ge=1,le=65535)
    siod_database: str = 'tembilahan_baru'
    siod_user: str = 'pusat'
    siod_password: str = ''
    siod_preset: str = 'RTH TBH PUSAT'
    siod_datetime_storage: str = 'utc'
    siod_rpc_timeout: int = Field(default=20,ge=1,le=120)
    siod_total_timeout: int = Field(default=240,ge=10,le=540)
    siod_max_records: int = Field(default=10000,ge=1,le=20000)

settings = Settings()
