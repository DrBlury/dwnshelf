from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .profiles import SourceProfiles

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_SITE_THEMES = {"system", "midnight", "daylight"}


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean (true or false)")


@dataclass(frozen=True, slots=True)
class Config:
    data_dir: Path
    library_dir: Path
    database_path: Path
    ytdlp_binary: str = "yt-dlp"
    ffprobe_binary: str = "ffprobe"
    ffmpeg_binary: str = "ffmpeg"
    cookie_file: Path | None = None
    plugin_cookie_file: Path | None = None
    source_profiles: SourceProfiles = field(default_factory=SourceProfiles)
    import_root: Path | None = None
    disabled_plugins: frozenset[str] = frozenset()
    worker_enabled: bool = True
    scan_on_start: bool = True
    max_probe_entries: int = 10_000
    job_poll_seconds: float = 1.0
    max_request_body_bytes: int = 6 * 1024 * 1024
    download_stall_seconds: float = 900.0
    preview_generation_wait_seconds: float = 3.0
    thumbnail_cache_max_bytes: int = 4 * 1024**3
    preview_cache_max_bytes: int = 8 * 1024**3
    playback_cache_max_bytes: int = 4 * 1024**3
    cache_maintenance_seconds: float = 900.0
    job_history_days: int = 90
    job_history_limit: int = 10_000
    site_name: str = "Dwnshelf"
    site_tagline: str = "Your library, on your terms."
    site_description: str = "A private, self-hosted media catalog."
    site_logo_url: str = "/static/brand/logo-mark.svg"
    site_accent: str = "#5B7CFA"
    site_theme: str = "system"
    oidc_issuer_url: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_redirect_uri: str | None = None
    oidc_provider_name: str = "identity provider"
    oidc_scopes: tuple[str, ...] = ("openid", "profile", "email")
    oidc_allowed_emails: frozenset[str] = frozenset()
    oidc_allowed_domains: frozenset[str] = frozenset()
    oidc_allow_all_users: bool = False
    auth_session_secret: str | None = None
    auth_cookie_secure: bool = True
    auth_session_max_age: int = 28_800
    trusted_hosts: tuple[str, ...] = ("*",)

    @property
    def auth_enabled(self) -> bool:
        return bool(self.oidc_issuer_url)

    @property
    def oidc_metadata_url(self) -> str | None:
        if not self.oidc_issuer_url:
            return None
        return f"{self.oidc_issuer_url.rstrip('/')}/.well-known/openid-configuration"

    def public_site_config(self) -> dict[str, object]:
        return {
            "name": self.site_name,
            "tagline": self.site_tagline,
            "description": self.site_description,
            "logo_url": self.site_logo_url,
            "accent": self.site_accent.upper(),
            "default_theme": self.site_theme,
            "auth_enabled": self.auth_enabled,
            "auth_provider": self.oidc_provider_name,
        }

    @property
    def thumbnail_cache_dir(self) -> Path:
        """SSD-friendly cache for thumbnails whose originals live with media files."""
        return self.data_dir / "thumbnail-cache"

    @property
    def preview_cache_dir(self) -> Path:
        """SSD cache for the small, lazily generated hover-preview frames."""
        return self.data_dir / "preview-cache"

    @classmethod
    def from_env(cls) -> Config:
        data_dir = Path(os.getenv("DWNSHELF_DATA_DIR", "./data")).expanduser().resolve()
        library_dir = Path(os.getenv("DWNSHELF_LIBRARY_DIR", "./library")).expanduser().resolve()
        default_database = data_dir / "dwnshelf.sqlite3"
        database_path = Path(
            os.getenv("DWNSHELF_DATABASE", "").strip() or default_database
        ).expanduser().resolve()
        import_value = os.getenv("DWNSHELF_YTDL_SUB_CONFIG_ROOT", "").strip()
        cookie_value = os.getenv("DWNSHELF_COOKIE_FILE", "").strip()
        plugin_cookie_value = os.getenv("DWNSHELF_PLUGIN_COOKIE_FILE", "").strip()
        disabled_plugins = frozenset(
            value.strip()
            for value in os.getenv("DWNSHELF_DISABLED_PLUGINS", "").split(",")
            if value.strip()
        )
        issuer = os.getenv("DWNSHELF_OIDC_ISSUER_URL", "").strip().rstrip("/")
        allowed_emails = frozenset(
            value.strip().casefold()
            for value in os.getenv("DWNSHELF_OIDC_ALLOWED_EMAILS", "").split(",")
            if value.strip()
        )
        allowed_domains = frozenset(
            value.strip().casefold().lstrip("@")
            for value in os.getenv("DWNSHELF_OIDC_ALLOWED_DOMAINS", "").split(",")
            if value.strip()
        )
        scopes = tuple(
            value
            for value in os.getenv(
                "DWNSHELF_OIDC_SCOPES", "openid profile email"
            ).split()
            if value
        )
        trusted_hosts = tuple(
            value.strip()
            for value in os.getenv("DWNSHELF_TRUSTED_HOSTS", "*").split(",")
            if value.strip()
        ) or ("*",)
        value = cls(
            data_dir=data_dir,
            library_dir=library_dir,
            database_path=database_path,
            ytdlp_binary=os.getenv("DWNSHELF_YTDLP_BINARY", "yt-dlp"),
            ffprobe_binary=os.getenv("DWNSHELF_FFPROBE_BINARY", "ffprobe"),
            ffmpeg_binary=os.getenv("DWNSHELF_FFMPEG_BINARY", "ffmpeg"),
            cookie_file=Path(cookie_value).expanduser().resolve() if cookie_value else None,
            plugin_cookie_file=(
                Path(plugin_cookie_value).expanduser().resolve()
                if plugin_cookie_value
                else data_dir / "plugin-session-cookies.txt"
            ),
            import_root=Path(import_value).expanduser().resolve() if import_value else None,
            disabled_plugins=disabled_plugins,
            source_profiles=SourceProfiles.load(os.getenv("DWNSHELF_SOURCE_PROFILES", "")),
            worker_enabled=_bool_env("DWNSHELF_WORKER_ENABLED", True),
            scan_on_start=_bool_env("DWNSHELF_SCAN_ON_START", True),
            max_probe_entries=int(os.getenv("DWNSHELF_MAX_PROBE_ENTRIES", "10000")),
            job_poll_seconds=float(os.getenv("DWNSHELF_JOB_POLL_SECONDS", "1")),
            max_request_body_bytes=int(
                os.getenv("DWNSHELF_MAX_REQUEST_BODY_BYTES", str(6 * 1024 * 1024))
            ),
            download_stall_seconds=float(
                os.getenv("DWNSHELF_DOWNLOAD_STALL_SECONDS", "900")
            ),
            preview_generation_wait_seconds=float(
                os.getenv("DWNSHELF_PREVIEW_WAIT_SECONDS", "3")
            ),
            thumbnail_cache_max_bytes=int(
                os.getenv(
                    "DWNSHELF_THUMBNAIL_CACHE_MAX_BYTES", str(4 * 1024**3)
                )
            ),
            preview_cache_max_bytes=int(
                os.getenv("DWNSHELF_PREVIEW_CACHE_MAX_BYTES", str(8 * 1024**3))
            ),
            playback_cache_max_bytes=int(
                os.getenv("DWNSHELF_PLAYBACK_CACHE_MAX_BYTES", str(4 * 1024**3))
            ),
            cache_maintenance_seconds=float(
                os.getenv("DWNSHELF_CACHE_MAINTENANCE_SECONDS", "900")
            ),
            job_history_days=int(os.getenv("DWNSHELF_JOB_HISTORY_DAYS", "90")),
            job_history_limit=int(os.getenv("DWNSHELF_JOB_HISTORY_LIMIT", "10000")),
            site_name=os.getenv("DWNSHELF_SITE_NAME", "Dwnshelf").strip(),
            site_tagline=os.getenv(
                "DWNSHELF_SITE_TAGLINE", "Your library, on your terms."
            ).strip(),
            site_description=os.getenv(
                "DWNSHELF_SITE_DESCRIPTION",
                "A private, self-hosted media catalog.",
            ).strip(),
            site_logo_url=os.getenv(
                "DWNSHELF_SITE_LOGO_URL", "/static/brand/logo-mark.svg"
            ).strip(),
            site_accent=os.getenv("DWNSHELF_SITE_ACCENT", "#5B7CFA").strip(),
            site_theme=os.getenv("DWNSHELF_SITE_THEME", "system").strip().lower(),
            oidc_issuer_url=issuer or None,
            oidc_client_id=os.getenv("DWNSHELF_OIDC_CLIENT_ID", "").strip() or None,
            oidc_client_secret=(
                os.getenv("DWNSHELF_OIDC_CLIENT_SECRET", "").strip() or None
            ),
            oidc_redirect_uri=(
                os.getenv("DWNSHELF_OIDC_REDIRECT_URI", "").strip() or None
            ),
            oidc_provider_name=os.getenv(
                "DWNSHELF_OIDC_PROVIDER_NAME", "identity provider"
            ).strip(),
            oidc_scopes=scopes,
            oidc_allowed_emails=allowed_emails,
            oidc_allowed_domains=allowed_domains,
            oidc_allow_all_users=_bool_env("DWNSHELF_OIDC_ALLOW_ALL_USERS", False),
            auth_session_secret=(
                os.getenv("DWNSHELF_AUTH_SESSION_SECRET", "").strip() or None
            ),
            auth_cookie_secure=_bool_env("DWNSHELF_AUTH_COOKIE_SECURE", True),
            auth_session_max_age=int(
                os.getenv("DWNSHELF_AUTH_SESSION_MAX_AGE", "28800")
            ),
            trusted_hosts=trusted_hosts,
        )
        value.validate()
        return value

    @staticmethod
    def _validate_web_url(value: str, setting: str, *, allow_relative: bool) -> None:
        if "\\" in value or any(ord(character) < 32 for character in value):
            raise ValueError(f"{setting} is not a safe web URL")
        try:
            parsed = urlsplit(value)
            _ = parsed.port
        except ValueError as exc:
            raise ValueError(f"{setting} is not a safe web URL") from exc
        if allow_relative and value.startswith("/") and not value.startswith("//"):
            return
        local_http = parsed.scheme == "http" and parsed.hostname in {
            "localhost",
            "127.0.0.1",
            "::1",
        }
        if parsed.scheme != "https" and not local_http:
            raise ValueError(f"{setting} must use HTTPS (or localhost HTTP)")
        if not parsed.hostname or parsed.username or parsed.password:
            raise ValueError(f"{setting} is not a safe web URL")

    def validate(self) -> None:
        if not 1 <= self.max_probe_entries <= 100_000:
            raise ValueError("DWNSHELF_MAX_PROBE_ENTRIES must be between 1 and 100000")
        if not 0.1 <= self.job_poll_seconds <= 60:
            raise ValueError("DWNSHELF_JOB_POLL_SECONDS must be between 0.1 and 60")
        if not 1_048_576 <= self.max_request_body_bytes <= 100 * 1024**2:
            raise ValueError(
                "DWNSHELF_MAX_REQUEST_BODY_BYTES must be between 1 MB and 100 MB"
            )
        if not 60 <= self.download_stall_seconds <= 86_400:
            raise ValueError(
                "DWNSHELF_DOWNLOAD_STALL_SECONDS must be between 60 and 86400"
            )
        if not 0.1 <= self.preview_generation_wait_seconds <= 30:
            raise ValueError("DWNSHELF_PREVIEW_WAIT_SECONDS must be between 0.1 and 30")
        for value, setting in (
            (self.thumbnail_cache_max_bytes, "DWNSHELF_THUMBNAIL_CACHE_MAX_BYTES"),
            (self.preview_cache_max_bytes, "DWNSHELF_PREVIEW_CACHE_MAX_BYTES"),
        ):
            if not 16 * 1024**2 <= value <= 1024**4:
                raise ValueError(f"{setting} must be between 16 MB and 1 TB")
        if self.playback_cache_max_bytes and not 16 * 1024**2 <= self.playback_cache_max_bytes <= 1024**4:
            raise ValueError("DWNSHELF_PLAYBACK_CACHE_MAX_BYTES must be zero or between 16 MB and 1 TB")
        if not 30 <= self.cache_maintenance_seconds <= 86_400:
            raise ValueError(
                "DWNSHELF_CACHE_MAINTENANCE_SECONDS must be between 30 and 86400"
            )
        if not 1 <= self.job_history_days <= 3650:
            raise ValueError("DWNSHELF_JOB_HISTORY_DAYS must be between 1 and 3650")
        if not 100 <= self.job_history_limit <= 1_000_000:
            raise ValueError("DWNSHELF_JOB_HISTORY_LIMIT must be between 100 and 1000000")
        if not self.site_name or len(self.site_name) > 60:
            raise ValueError("DWNSHELF_SITE_NAME must contain 1 to 60 characters")
        if not self.site_tagline or len(self.site_tagline) > 120:
            raise ValueError("DWNSHELF_SITE_TAGLINE must contain 1 to 120 characters")
        if not self.site_description or len(self.site_description) > 240:
            raise ValueError(
                "DWNSHELF_SITE_DESCRIPTION must contain 1 to 240 characters"
            )
        if not self.oidc_provider_name or len(self.oidc_provider_name) > 60:
            raise ValueError(
                "DWNSHELF_OIDC_PROVIDER_NAME must contain 1 to 60 characters"
            )
        if not _HEX_COLOR.fullmatch(self.site_accent):
            raise ValueError("DWNSHELF_SITE_ACCENT must be a six-digit hex color")
        if self.site_theme not in _SITE_THEMES:
            raise ValueError(
                "DWNSHELF_SITE_THEME must be system, midnight, or daylight"
            )
        self._validate_web_url(
            self.site_logo_url, "DWNSHELF_SITE_LOGO_URL", allow_relative=True
        )
        if not 300 <= self.auth_session_max_age <= 2_592_000:
            raise ValueError(
                "DWNSHELF_AUTH_SESSION_MAX_AGE must be between 300 and 2592000"
            )
        if "*" in self.trusted_hosts and len(self.trusted_hosts) > 1:
            raise ValueError("DWNSHELF_TRUSTED_HOSTS cannot mix * with named hosts")
        if not self.auth_enabled:
            return
        if self.oidc_issuer_url is None:
            raise ValueError("DWNSHELF_OIDC_ISSUER_URL is required for OIDC")
        self._validate_web_url(
            self.oidc_issuer_url, "DWNSHELF_OIDC_ISSUER_URL", allow_relative=False
        )
        issuer_parts = urlsplit(self.oidc_issuer_url)
        if issuer_parts.query or issuer_parts.fragment:
            raise ValueError(
                "DWNSHELF_OIDC_ISSUER_URL cannot contain a query or fragment"
            )
        if self.oidc_redirect_uri:
            self._validate_web_url(
                self.oidc_redirect_uri,
                "DWNSHELF_OIDC_REDIRECT_URI",
                allow_relative=False,
            )
        if not self.oidc_client_id or not self.oidc_client_secret:
            raise ValueError(
                "OIDC requires DWNSHELF_OIDC_CLIENT_ID and DWNSHELF_OIDC_CLIENT_SECRET"
            )
        if not self.auth_session_secret or len(self.auth_session_secret) < 32:
            raise ValueError(
                "OIDC requires DWNSHELF_AUTH_SESSION_SECRET with at least 32 characters"
            )
        if "openid" not in self.oidc_scopes:
            raise ValueError("DWNSHELF_OIDC_SCOPES must include openid")
        if not (
            self.oidc_allow_all_users
            or self.oidc_allowed_emails
            or self.oidc_allowed_domains
        ):
            raise ValueError(
                "OIDC requires an email/domain allowlist or explicit "
                "DWNSHELF_OIDC_ALLOW_ALL_USERS=true"
            )

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.thumbnail_cache_dir.mkdir(parents=True, exist_ok=True)
        self.preview_cache_dir.mkdir(parents=True, exist_ok=True)
        self.library_dir.mkdir(parents=True, exist_ok=True)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
