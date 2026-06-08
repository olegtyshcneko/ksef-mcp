from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ksef_mcp.identifiers import normalize_nip


class KsefEnvironment(StrEnum):
    TEST = "test"
    DEMO = "demo"
    PROD = "prod"


class AuthMode(StrEnum):
    TOKEN = "token"
    CERTIFICATE = "certificate"


class McpTransport(StrEnum):
    STDIO = "stdio"
    HTTP = "http"


class KnowledgeMode(StrEnum):
    OFF = "off"
    FTS = "fts"
    VECTOR = "vector"
    HYBRID = "hybrid"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    ksef_env: KsefEnvironment = KsefEnvironment.TEST
    ksef_nip: str
    ksef_test_nip: str | None = None
    ksef_allow_real_nip_in_test: bool = False
    ksef_require_test_ready: bool = True
    ksef_auth_mode: AuthMode = AuthMode.TOKEN
    ksef_token: str | None = None
    ksef_cert_path: Path | None = None
    ksef_cert_password: str | None = None
    ksef_allow_prod: bool = False
    confirmation_ttl_seconds: int = 900
    ksef_ledger_db_path: Path = Path("./data/ksef_mcp.sqlite3")
    invoice_preview_output_dir: Path = Path("./data/invoice_previews")
    seller_profile_path: Path = Path("./seller_profile.yaml")
    mcp_transport: McpTransport = McpTransport.STDIO
    mcp_http_host: str = "0.0.0.0"
    mcp_http_port: int = 8080
    mcp_public_url: str | None = None
    oauth_issuer: str | None = None
    oauth_audience: str | None = None
    oauth_jwks_url: str | None = None
    oauth_required_scopes: str = "ksef.mcp"
    knowledge_mode: KnowledgeMode = KnowledgeMode.OFF
    embedding_model: str = "BAAI/bge-m3"
    local_llm_base_url: str | None = None
    local_llm_model: str | None = None
    nbp_api_base_url: str = "https://api.nbp.pl/api"
    mf_vat_api_base_url: str = "https://wl-api.mf.gov.pl"
    mf_vat_cache_ttl_seconds: int = 86_400
    vies_api_base_url: str = "https://ec.europa.eu/taxation_customs/vies/rest-api"
    krs_api_base_url: str = "https://api-krs.ms.gov.pl"
    krs_register: str = Field(default="P", pattern=r"^[PS]$")
    gus_regon_api_key: str | None = None
    gus_regon_service_url: str = (
        "https://wyszukiwarkaregon.stat.gov.pl/wsBIR/UslugaBIRzewnPubl.svc"
    )
    gus_regon_wsdl_url: str = (
        "https://wyszukiwarkaregon.stat.gov.pl/wsBIR/wsdl/"
        "UslugaBIRzewnPubl-ver11-prod.wsdl"
    )
    gus_regon_cache_ttl_seconds: int = 86_400
    log_level: str = Field(default="INFO", pattern=r"^[A-Za-z]+$")

    @property
    def test_nip(self) -> str:
        return self.ksef_test_nip or self.ksef_nip

    @property
    def prod_sends_enabled(self) -> bool:
        return self.ksef_env is KsefEnvironment.PROD and self.ksef_allow_prod

    @property
    def real_nip_used_for_test(self) -> bool:
        return normalize_nip(self.test_nip) == normalize_nip(self.ksef_nip)

    @property
    def remote_oauth_configured(self) -> bool:
        return self.mcp_transport is McpTransport.HTTP and not self.http_transport_errors

    @property
    def http_transport_errors(self) -> list[str]:
        if self.mcp_transport is not McpTransport.HTTP:
            return []

        errors: list[str] = []
        required = {
            "MCP_PUBLIC_URL": self.mcp_public_url,
            "OAUTH_ISSUER": self.oauth_issuer,
            "OAUTH_AUDIENCE": self.oauth_audience,
            "OAUTH_JWKS_URL": self.oauth_jwks_url,
        }
        for env_name, value in required.items():
            if not value:
                errors.append(f"{env_name} is required for MCP_TRANSPORT=http.")
        for env_name, value in (
            ("MCP_PUBLIC_URL", self.mcp_public_url),
            ("OAUTH_ISSUER", self.oauth_issuer),
            ("OAUTH_JWKS_URL", self.oauth_jwks_url),
        ):
            if value and not _is_https_or_localhost(value):
                errors.append(f"{env_name} must be an HTTPS URL for MCP_TRANSPORT=http.")
        return errors

    @property
    def oauth_required_scope_list(self) -> list[str]:
        return [scope for scope in self.oauth_required_scopes.split() if scope]


def _is_https_or_localhost(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return True
    return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
