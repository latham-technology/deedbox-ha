"""Client for Deedbox's Home Assistant API.

Home Assistant always calls Deedbox. Deedbox never needs to reach Home Assistant.
"""

from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import BASE_URL

TIMEOUT = ClientTimeout(total=30)


class DeedboxError(Exception):
    """Something went wrong talking to Deedbox."""


class DeedboxConnectionError(DeedboxError):
    """Deedbox can't be reached, or is failing."""


class DeedboxRateLimitError(DeedboxConnectionError):
    """Too many requests."""

    def __init__(self, retry_after: int | None) -> None:
        """Keep how many seconds Deedbox asked us to wait."""
        super().__init__("Deedbox is limiting requests")
        self.retry_after = retry_after


class DeedboxAuthError(DeedboxError):
    """The token is wrong or was revoked."""


class DeedboxForbiddenError(DeedboxError):
    """The token is real, but it or the household's plan doesn't allow this."""


class DeedboxResponseError(DeedboxError):
    """Something answered, but not a Deedbox this integration understands."""


class DeedboxTaskChangedError(DeedboxError):
    """The task was completed, rescheduled or deleted since it was listed."""


@dataclass(frozen=True, slots=True)
class DeedboxData:
    """One poll's worth of data."""

    household_id: str
    household: str | None
    summary: dict[str, Any]
    tasks: list[dict[str, Any]]


def normalize_token(value: str) -> str:
    """Accept a token pasted with a Bearer prefix."""
    return value.strip().removeprefix("Bearer ").strip()


class DeedboxClient:
    """Talks to Deedbox as one household."""

    def __init__(self, session: ClientSession, token: str) -> None:
        """Set up the client."""
        self._session = session
        self._base = f"{BASE_URL}/api/home-assistant"
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

    async def get_data(self) -> DeedboxData:
        """Fetch the summary and the task list."""
        # One after the other, so a refused token is one failed request, not two.
        summary = await self._request("GET", "/summary")
        tasks = (await self._request("GET", "/tasks")).get("tasks")

        household_id = summary.get("household_id")
        if not isinstance(household_id, str) or not isinstance(tasks, list):
            raise DeedboxResponseError("Unexpected response")

        return DeedboxData(household_id, summary.get("household"), summary, tasks)

    async def complete_task(
        self, task_id: str, due_on: str | None, completed_by: str | None
    ) -> None:
        """Mark a task done today, as long as it's still due when we think it is."""
        await self._request(
            "POST",
            f"/tasks/{task_id}/complete",
            {"due_on": due_on, "completed_by": completed_by},
            task=True,
        )

    async def record_usage(self, task_id: str, amount: float) -> None:
        """Add usage since the last reading to a usage-based task."""
        await self._request(
            "POST", "/usage", {"task_id": task_id, "amount": amount}, task=True
        )

    async def _request(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None = None,
        *,
        task: bool = False,
    ) -> dict[str, Any]:
        try:
            async with self._session.request(
                method,
                f"{self._base}{path}",
                headers=self._headers,
                json=json,
                timeout=TIMEOUT,
                # The API never redirects, and following one could turn a POST into a GET.
                allow_redirects=False,
            ) as response:
                self._raise_for_status(response.status, response.headers, task)
                body = await response.json(content_type=None)
        except (ClientError, TimeoutError) as err:
            raise DeedboxConnectionError(str(err) or type(err).__name__) from err
        except ValueError as err:
            raise DeedboxResponseError("Not JSON") from err

        if not isinstance(body, dict):
            raise DeedboxResponseError("Unexpected response")
        return body

    @staticmethod
    def _raise_for_status(status: int, headers: Any, task: bool) -> None:
        if status == HTTPStatus.OK:
            return
        if status == HTTPStatus.UNAUTHORIZED:
            raise DeedboxAuthError("Token refused")
        if status == HTTPStatus.FORBIDDEN:
            raise DeedboxForbiddenError("Not allowed")
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            retry_after = headers.get("Retry-After", "")
            raise DeedboxRateLimitError(
                int(retry_after) if retry_after.isdecimal() else None
            )
        if task and status in (HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT):
            raise DeedboxTaskChangedError("Task changed")
        if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise DeedboxConnectionError(f"HTTP {status}")
        raise DeedboxResponseError(f"HTTP {status}")
