"""Backend-independent parts of the output dock widget."""

from dataclasses import dataclass

from himena.plugins import config_field

LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


@dataclass
class OutputConfig:
    """Configuration for the output widget."""

    format: str = config_field(
        default="[%(asctime)s %(name)s %(levelname)s]\n%(message)s",
        tooltip="The logger format",
        label="Log Format",
    )
    date_format: str = config_field(
        default="%Y-%m-%d %H:%M:%S",
        tooltip="The logger date format",
        label="Log Date Format",
    )
