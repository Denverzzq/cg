from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuthResult:
    ok: bool
    user: dict[str, Any] | None = None
    code: str | None = None
    error: str | None = None
    captcha_image: str | None = None
    auth_state: dict[str, Any] = field(default_factory=dict)


@dataclass
class PreviewResult:
    ok: bool
    plan: dict[str, Any] | None = None
    error: str | None = None
    code: str | None = None
    reference_checks: list[dict[str, Any]] = field(default_factory=list)
    checked_count: int = 0


class RunningProvider(ABC):
    """Pluggable backend boundary for campus running authentication, records, and submission."""

    @abstractmethod
    def authenticate(
        self,
        student_id: str,
        password: str,
        captcha_code: str,
        auth_state: dict[str, Any],
    ) -> AuthResult:
        """Verify student credentials and optional captcha without persisting plaintext passwords."""

    @abstractmethod
    def refresh_captcha(self, auth_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Generate or fetch a fresh captcha data URI and updated session auth state."""

    @abstractmethod
    def list_terms(self, user: dict[str, Any]) -> list[dict[str, Any]]:
        """Return available academic terms for the user."""

    @abstractmethod
    def fetch_records(self, user: dict[str, Any], term_id: str | None) -> dict[str, Any]:
        """Return {term, records: {data: [...]}, analysis: {...}} for the requested term."""

    @abstractmethod
    def preview_run(
        self,
        user: dict[str, Any],
        target_km: float | None,
        duration_min: float | None,
        now_ts: float | None = None,
    ) -> PreviewResult:
        """Build a runnable scheme by sampling historical routes and validating schedule rules."""

    @abstractmethod
    def submit_run(
        self,
        user: dict[str, Any],
        plan: dict[str, Any],
        begin_at: float,
        end_at: float,
        job_id: str,
    ) -> dict[str, Any]:
        """Submit a completed timed run and return the newly created pending record."""

    @abstractmethod
    def check_review(
        self,
        user: dict[str, Any],
        record_id: str,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        """Check and update school audit review status for a submitted record."""
