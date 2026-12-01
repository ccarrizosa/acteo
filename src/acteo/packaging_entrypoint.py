"""Packaging-safe executable entrypoint for Acteo."""

from __future__ import annotations

import os
import platform
import re
import sys
import tomllib
from collections.abc import Mapping
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Optional

from acteo.settings import default_config_dir


def startup_log_path(
    platform_name: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Optional[Path]:
    """Return the writable frozen-Windows startup diagnostics log path.

    Args:
        platform_name: Optional platform override for testing.
        environ: Optional environment mapping for testing.

    Returns:
        The startup log path for frozen Windows builds, or ``None`` on source,
        Linux, macOS, or when the log directory cannot be created.
    """
    if not getattr(sys, "frozen", False):
        return None

    platform_value = platform_name or sys.platform
    if platform_value != "win32":
        return None

    environment = environ if environ is not None else os.environ
    try:
        log_dir = Path(default_config_dir("win32", environment)) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "acteo-startup.log"
        if not log_dir.is_dir():
            return None
        return log_path
    except (OSError, RuntimeError):
        return None


def _application_version() -> str:
    """Return the build version without exposing local repository paths.

    Returns:
        The configured build version, project version, or ``unknown``.
    """
    configured = os.environ.get("ACTEO_VERSION", "").strip()
    if configured:
        return configured

    try:
        project_file = Path(__file__).resolve().parents[2] / "pyproject.toml"
        with project_file.open("rb") as pyproject:
            return str(tomllib.load(pyproject)["tool"]["poetry"]["version"])
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError):
        return "unknown"


def _pyinstaller_build_identifier() -> str:
    """Return a safe PyInstaller build identifier for diagnostics.

    Returns:
        Installed PyInstaller version, or ``not-installed`` for source runs.
    """
    try:
        return version("pyinstaller")
    except PackageNotFoundError:
        return "not-installed"


def _sanitize_diagnostic_text(text: str) -> str:
    """Remove common local paths and environment-secret values from text.

    Args:
        text: Exception or diagnostic text to sanitize.

    Returns:
        Text with home, username, and configured secret values redacted.
    """
    sanitized = text
    for key in (
        "HOME",
        "USER",
        "USERNAME",
        "LOCALAPPDATA",
        "APPDATA",
        "ACTEO_VERSION",
    ):
        value = os.environ.get(key)
        if value:
            sanitized = sanitized.replace(value, "<redacted>")

    for key, value in os.environ.items():
        lowered = key.lower()
        if any(marker in lowered for marker in ("password", "secret", "token", "credential", "api_key")):
            if value:
                sanitized = sanitized.replace(value, "<redacted>")

    # Redact Windows/Unix absolute paths and usernames without logging folder contents.
    sanitized = re.sub(r"[A-Za-z]:\\[^\s]+", "<local-path>", sanitized)
    sanitized = re.sub(r"/(?:Users|home)/[^/\r\n\t]+(?:/[^\r\n\t]*)?", "<local-path>", sanitized)

    return " ".join(sanitized.split())[:500]


def _diagnostic_failure_type(error: BaseException) -> str:
    """Classify a startup failure without exposing exception details.

    Args:
        error: Exception raised during startup.

    Returns:
        A stable diagnostic category for the startup log.
    """
    text = str(error).lower()
    if "qt" in text or "platform plugin" in text or "qpa" in text:
        return "qt-platform-plugin"
    if isinstance(error, (FileNotFoundError, ModuleNotFoundError)):
        return "missing-resource-or-module"
    if "schema" in text or "settings.schema" in text:
        return "missing-resource-or-module"
    if "resource" in text or "meipass" in text:
        return "missing-resource-or-module"
    return "application-startup"


def write_startup_diagnostic(error: BaseException) -> Optional[Path]:
    """Write a concise startup exception record for frozen Windows builds.

    Args:
        error: Exception raised during application startup.

    Returns:
        The diagnostics log path when written, otherwise ``None``.
    """
    log_path = startup_log_path()
    if log_path is None:
        return None

    try:
        lines = (
            "Acteo startup diagnostics",
            f"timestamp={datetime.now(timezone.utc).isoformat()}",
            f"version={_application_version()}",
            f"python={platform.python_version()}",
            f"pyinstaller={bool(getattr(sys, 'frozen', False))}",
            f"pyinstaller_build={_pyinstaller_build_identifier()}",
            f"failure_type={_diagnostic_failure_type(error)}",
            f"os={platform.system()} {platform.machine()}",
            f"entry_module={__name__}",
            f"qt_platform={os.environ.get('QT_QPA_PLATFORM', 'default')}",
            f"exception={type(error).__name__}: {_sanitize_diagnostic_text(str(error))}",
        )
        log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return log_path
    except OSError:
        return None


def main() -> int:
    """Load and run the Acteo application entrypoint.

    Returns:
        Exit status returned by the application.
    """
    from acteo.main import main as application_main

    return application_main()


def run() -> int:
    """Run Acteo and return an exit status with Windows startup diagnostics.

    Returns:
        Exit code returned by Acteo, or one when startup raises an exception.
    """
    try:
        return main()
    except Exception as exc:
        write_startup_diagnostic(exc)
        return 1


if __name__ == "__main__":
    sys.exit(run())
