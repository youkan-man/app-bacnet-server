"""MS/TP configuration only; opening serial devices belongs to the link adapter."""
from pathlib import PurePosixPath
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class MSTPConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: str = Field(min_length=6, max_length=240)
    baud: Literal[9600, 19200, 38400, 57600, 76800, 115200] = 38400
    max_master: int = Field(default=127, ge=0, le=127)
    max_info_frames: int = Field(default=1, ge=1, le=255)

    @field_validator("device")
    @classmethod
    def device_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if not value.startswith("/dev/") or ".." in path.parts or "\x00" in value or "\n" in value:
            raise ValueError("MS/TP device must be an absolute /dev/ TTY path without traversal")
        return str(path)
