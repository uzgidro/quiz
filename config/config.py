"""
Configuration loader for Quiz Bot.
Loads settings from config.yaml with environment variable substitution.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

load_dotenv()

CONFIG_PATH = Path(__file__).parent / "config.yaml"


@dataclass
class BotConfig:
    token: str
    admin_id: int


@dataclass
class WebhookConfig:
    host: str
    path: str
    secret: str

    @property
    def url(self) -> str:
        return f"{self.host}{self.path}"


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8080


@dataclass
class ApiConfig:
    base_url: str


@dataclass
class FilesConfig:
    results: str = "data/results.csv"
    user_progress: str = "data/user_progress.json"


@dataclass
class SchedulerJobConfig:
    hour: int = 9
    minute: int = 0


@dataclass
class SchedulerConfig:
    timezone: str = "Asia/Tashkent"
    daily_question: SchedulerJobConfig = field(default_factory=SchedulerJobConfig)


@dataclass
class MessagesConfig:
    ru: dict[str, str] = field(default_factory=dict)
    uz: dict[str, str] = field(default_factory=dict)

    def get(self, lang: str, key: str, **kwargs) -> str:
        """Get localized message with optional formatting."""
        messages = self.ru if lang == "ru" else self.uz
        message = messages.get(key, f"[{key}]")
        if kwargs:
            message = message.format(**kwargs)
        return message


@dataclass
class Config:
    bot: BotConfig
    webhook: WebhookConfig
    server: ServerConfig
    api: ApiConfig
    files: FilesConfig
    scheduler: SchedulerConfig
    messages: MessagesConfig


def _substitute_env_vars(value: Any) -> Any:
    """Recursively substitute ${VAR} patterns with environment variables."""
    if isinstance(value, str):
        pattern = r'\$\{(\w+)\}'
        matches = re.findall(pattern, value)
        for var_name in matches:
            env_value = os.getenv(var_name, "")
            value = value.replace(f"${{{var_name}}}", env_value)
        return value
    elif isinstance(value, dict):
        return {k: _substitute_env_vars(v) for k, v in value.items()}
    elif isinstance(value, list):
        return [_substitute_env_vars(item) for item in value]
    return value


def load_config(config_path: Path = CONFIG_PATH) -> Config:
    """Load and parse configuration from YAML file."""
    with open(config_path, "r", encoding="utf-8") as f:
        raw_config = yaml.safe_load(f)

    # Substitute environment variables
    config_data = _substitute_env_vars(raw_config)

    # Build config objects
    bot = BotConfig(
        token=config_data["bot"]["token"],
        admin_id=int(config_data["bot"]["admin_id"]),
    )

    webhook = WebhookConfig(
        host=config_data["webhook"]["host"],
        path=config_data["webhook"]["path"],
        secret=config_data["webhook"]["secret"],
    )

    server_data = config_data.get("server", {})
    server = ServerConfig(
        host=server_data.get("host", "0.0.0.0"),
        port=server_data.get("port", 8080),
    )

    api = ApiConfig(base_url=config_data["api"]["base_url"])

    files_data = config_data.get("files", {})
    files = FilesConfig(
        results=files_data.get("results", "data/results.csv"),
        user_progress=files_data.get("user_progress", "data/user_progress.json"),
    )

    scheduler_data = config_data.get("scheduler", {})
    daily_q = scheduler_data.get("daily_question", {})
    scheduler = SchedulerConfig(
        timezone=scheduler_data.get("timezone", "Asia/Tashkent"),
        daily_question=SchedulerJobConfig(
            hour=daily_q.get("hour", 9),
            minute=daily_q.get("minute", 0),
        ),
    )

    messages_data = config_data.get("messages", {})
    messages = MessagesConfig(
        ru=messages_data.get("ru", {}),
        uz=messages_data.get("uz", {}),
    )

    return Config(
        bot=bot,
        webhook=webhook,
        server=server,
        api=api,
        files=files,
        scheduler=scheduler,
        messages=messages,
    )


# Global config instance
config = load_config()
