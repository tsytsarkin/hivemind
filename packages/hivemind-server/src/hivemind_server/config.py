"""Runtime configuration, all env-overridable. Safe defaults bind localhost only."""
from __future__ import annotations

import math
import os
import tomllib
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


class Config:
    def __init__(self) -> None:
        self.data_dir = Path(_env("HIVEMIND_DATA_DIR", str(Path.home() / "hivemind-data")))
        self.host = _env("HIVEMIND_HOST", "127.0.0.1")            # deploy sets 0.0.0.0 (private NICs)
        self.port = int(_env("HIVEMIND_PORT", "8787"))
        self.public_url = _env("HIVEMIND_PUBLIC_URL", f"http://{self.host}:{self.port}")
        self.tokens_path = Path(_env("HIVEMIND_TOKENS", str(self.data_dir / "tokens.json")))
        self.identities_path = Path(_env("HIVEMIND_IDENTITIES",
                                        str(self.data_dir / "identities.json")))
        self.max_projects_per_user = int(_env("HIVEMIND_MAX_PROJECTS_PER_USER", "50"))
        self.max_blob_bytes = int(_env("HIVEMIND_MAX_BLOB", str(2 * 1024 * 1024 * 1024)))  # 2 GiB
        self.blob_grace_seconds = int(_env("HIVEMIND_BLOB_GRACE", "259200"))               # 72h: time to attach
        self.mcp_session_idle_timeout = float(
            _env("HIVEMIND_MCP_SESSION_IDLE_TIMEOUT", "1800"))
        if not math.isfinite(self.mcp_session_idle_timeout) or \
                self.mcp_session_idle_timeout <= 0:
            raise ValueError("HIVEMIND_MCP_SESSION_IDLE_TIMEOUT must be a positive number")
        # The agent bus keeps no configurable state: presence is the WebSocket and the
        # offline queue is bounded in bus_ws.py. The v1 knobs (session TTL, message TTL, lease,
        # max long-poll) described a poll/claim design that no longer exists.
        # DNS-rebinding host allowlist for the MCP transport. '*' disables the check (LAN/mesh).
        hosts = _env("HIVEMIND_ALLOWED_HOSTS", "*")
        self.allowed_hosts = [h.strip() for h in hosts.split(",") if h.strip()]
        self.require_auth = _env("HIVEMIND_REQUIRE_AUTH", "1") not in ("0", "false", "no")
        cfg_path = Path(_env("HIVEMIND_CONFIG_FILE", str(self.data_dir / "hivemind.toml")))
        settings = tomllib.loads(cfg_path.read_text()).get("web_ui", {}) if cfg_path.exists() else {}
        if not isinstance(settings, dict):
            raise ValueError("[web_ui] must be a TOML table")
        enabled = settings.get("enabled", True)
        host = settings.get("host", "127.0.0.1")
        port = settings.get("port", 8788)
        if type(enabled) is not bool or type(host) is not str or not host.strip() or \
                type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("invalid [web_ui] enabled, host or port")
        if "HIVEMIND_UI_ENABLED" in os.environ:
            value = os.environ["HIVEMIND_UI_ENABLED"].lower()
            if value not in ("1", "0", "true", "false", "yes", "no"):
                raise ValueError("HIVEMIND_UI_ENABLED must be true or false")
            enabled = value in ("1", "true", "yes")
        host = _env("HIVEMIND_UI_HOST", host)
        port = int(_env("HIVEMIND_UI_PORT", str(port)))
        if not host.strip() or not 1 <= port <= 65535:
            raise ValueError("invalid UI host or port")
        self.ui_enabled, self.ui_host, self.ui_port = enabled, host, port
        if enabled and port == self.port and (host == self.host or
                                              host in ("0.0.0.0", "::") or
                                              self.host in ("0.0.0.0", "::")):
            raise ValueError("web UI port conflicts with the MCP listener port")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "hivemind.db"

    def ensure_dirs(self) -> None:
        # Only the data dir. There is no server-level blob store: every blob lives under the
        # project that owns it (<project dir>/blobs, created by project.Project), and a
        # cross-project directory beside them would be somewhere a future code path could write
        # bytes that no project's ACL covers.
        self.data_dir.mkdir(parents=True, exist_ok=True)


_cfg: Config | None = None


def config() -> Config:
    global _cfg
    if _cfg is None:
        _cfg = Config()
    return _cfg
