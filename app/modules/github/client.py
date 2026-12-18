import json
import os
import re
from datetime import datetime
from typing import Any
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, Field, ValidationError

from app.core.exceptions import BadRequestError, ServiceUnavailableError
from app.shared.constants import (
    GITHUB_API_URL,
    GITHUB_API_VERSION,
    GITHUB_MAX_PAGES,
    GITHUB_NAME_PATTERN,
    GITHUB_PAGE_SIZE,
    GITHUB_TIMEOUT_SECONDS,
    TITLE_MAX_LENGTH,
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


class GitHubSourceItem(BaseModel):
    number: int = Field(gt=0)
    title: str
    state: str
    updated_at: datetime
    pull_request: dict[str, Any] | None = None


def fetch_items(owner: str, name: str) -> list[GitHubSourceItem]:
    if not all(
        re.fullmatch(GITHUB_NAME_PATTERN, part) and part not in {".", ".."}
        for part in (owner, name)
    ):
        raise BadRequestError("Invalid repository identifier.")
    # Token is supplied by deployment environment, never via database or API payload.
    token = os.getenv("ENGOPS_GITHUB_TOKEN")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "User-Agent": "engineering-operations-copilot",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    opener = build_opener(NoRedirect())
    items: list[GitHubSourceItem] = []
    for page in range(1, GITHUB_MAX_PAGES + 1):
        request = Request(
            f"{GITHUB_API_URL}/repos/{owner}/{name}/issues?state=all&per_page={GITHUB_PAGE_SIZE}&page={page}",
            headers=headers,
        )
        try:
            with opener.open(request, timeout=GITHUB_TIMEOUT_SECONDS) as response:
                raw_data = response.read(8 * 1024 * 1024 + 1)
                if len(raw_data) > 8 * 1024 * 1024:
                    raise ValueError("Response too large")
                data = json.loads(raw_data)
                has_next = 'rel="next"' in response.headers.get("Link", "")
            if not isinstance(data, list):
                raise TypeError("Unexpected upstream payload")
            for raw in data:
                item = GitHubSourceItem.model_validate(raw)
                item.title = item.title[:TITLE_MAX_LENGTH]
                items.append(item)
        except (
            URLError,
            TimeoutError,
            TypeError,
            ValueError,
            ValidationError,
            OSError,
        ):
            raise ServiceUnavailableError(
                "GitHub read failed; no changes saved."
            ) from None
        if not has_next:
            return items

    raise ServiceUnavailableError(
        "GitHub repository exceeds the initial sync page limit; no changes saved."
    )
