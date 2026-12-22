"""Composition-time settings. No configuration is read by domain models."""
from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    role: str = "server"
    state_dir: Path = Path("state")
    host: str = "127.0.0.1"
    port: int = 8080
    sc_credentials_dir: Path | None = None
    mstp_helper: Path = Path("/usr/local/bin/bacnet-mstp-bridge")
    autostart: bool = False
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "[::1]")
    allowed_origins: tuple[str, ...] = ()

    def __post_init__(self):
        if not 1 <= self.port <= 65535:
            raise ValueError("Invalid HTTP port")

    @classmethod
    def from_env(cls, role: str | None = None) -> "Settings":
        selected = role or os.getenv("BACNET_ROLE", "server")
        if selected not in {"server", "client"}:
            raise ValueError("BACNET_ROLE must be server or client")
        return cls(
            role=selected,
            state_dir=Path(os.getenv("WORKBENCH_STATE_DIR", "state")),
            host=os.getenv("WORKBENCH_HOST", "127.0.0.1"),
            port=int(os.getenv("WORKBENCH_PORT", "8081" if selected == "client" else "8080")),
            sc_credentials_dir=Path(os.environ["WORKBENCH_SC_CREDENTIALS_DIR"]) if os.getenv("WORKBENCH_SC_CREDENTIALS_DIR") else None,
            mstp_helper=Path(os.getenv("WORKBENCH_MSTP_HELPER", "/usr/local/bin/bacnet-mstp-bridge")),
            autostart=os.getenv("BACNET_AUTOSTART", "false").lower() == "true",
            allowed_hosts=tuple(x.strip() for x in os.getenv(
                "WORKBENCH_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(",") if x.strip()),
            allowed_origins=tuple(x.strip() for x in os.getenv(
                "WORKBENCH_ALLOWED_ORIGINS", "").split(",") if x.strip()),
        )
