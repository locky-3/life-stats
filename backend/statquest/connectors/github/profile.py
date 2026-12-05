"""Read the account's canonical activity calendar without changing ingest state."""

import asyncio
from datetime import date

import httpx
from pydantic import BaseModel, Field, ValidationError

from statquest.api.schemas import GitHubContributionDay, GitHubProfile, GitHubRepository
from statquest.connectors.github import github_credentials
from statquest.contracts import ConnectorError, ConnectorSettings

MAX_AVATAR_ID = 2**63 - 1
AVATAR_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
_MAX_AVATAR_BYTES = 256 * 1024
_PROFILE_DEADLINE_SECONDS = 10
_AVATAR_DEADLINE_SECONDS = 5
_PROFILE_UNAVAILABLE = "GitHub profile is unavailable"
_AVATAR_UNAVAILABLE = "GitHub avatar is unavailable"

_QUERY = """
query StatquestProfile($login: String!) {
  user(login: $login) {
    login
    name
    databaseId
    repositories(first: 24, ownerAffiliations: [OWNER],
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      nodes { nameWithOwner isPrivate }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""


class _Repository(BaseModel):
    nameWithOwner: str = Field(min_length=1)
    isPrivate: bool = Field(strict=True)


class _Day(BaseModel):
    day: date = Field(alias="date", strict=True)
    contributionCount: int = Field(ge=0, strict=True)


class _Week(BaseModel):
    contributionDays: list[_Day]


class _Calendar(BaseModel):
    totalContributions: int = Field(ge=0, strict=True)
    weeks: list[_Week]


class _Collection(BaseModel):
    contributionCalendar: _Calendar | None


class _Repositories(BaseModel):
    nodes: list[_Repository | None] | None


class _User(BaseModel):
    login: str = Field(min_length=1)
    name: str | None = None
    databaseId: int | None = Field(default=None, gt=0, le=MAX_AVATAR_ID, strict=True)
    repositories: _Repositories | None = None
    contributionsCollection: _Collection | None = None


class _Data(BaseModel):
    user: _User


class _ProfileResponse(BaseModel):
    data: _Data
    errors: list[object] = Field(default_factory=list)


async def get_profile(settings: ConnectorSettings) -> GitHubProfile:
    login, token = github_credentials(settings)
    try:
        async with (
            asyncio.timeout(_PROFILE_DEADLINE_SECONDS),
            httpx.AsyncClient(timeout=10, follow_redirects=False) as client,
        ):
            response = await client.post(
                "https://api.github.com/graphql",
                headers={"Authorization": f"Bearer {token}"},
                json={"query": _QUERY, "variables": {"login": login}},
            )
            response.raise_for_status()
        payload = _ProfileResponse.model_validate_json(response.content)
    except (httpx.HTTPError, TimeoutError, ValidationError):
        raise ConnectorError(_PROFILE_UNAVAILABLE) from None
    user = payload.data.user
    calendar = user.contributionsCollection.contributionCalendar if user.contributionsCollection else None
    nodes = user.repositories.nodes if user.repositories else None
    repositories = [
        GitHubRepository(name=repo.nameWithOwner, private=repo.isPrivate)
        for repo in nodes or []
        if repo is not None
    ]
    public_text = [user.login, user.name or "", *(repo.name for repo in repositories)]
    if any(token in value for value in public_text):
        raise ConnectorError(_PROFILE_UNAVAILABLE)
    return GitHubProfile(
        login=user.login,
        name=user.name,
        avatar_id=user.databaseId,
        repositories=repositories,
        total_contributions=calendar.totalContributions if calendar else None,
        days=[
            GitHubContributionDay(day=day.day, count=day.contributionCount)
            for week in calendar.weeks
            for day in week.contributionDays
        ]
        if calendar
        else [],
        partial=bool(payload.errors),
    )


async def get_avatar(avatar_id: int) -> tuple[bytes, str]:
    try:
        async with (
            asyncio.timeout(_AVATAR_DEADLINE_SECONDS),
            httpx.AsyncClient(timeout=5, follow_redirects=False) as client,
            client.stream(
                "GET",
                f"https://avatars.githubusercontent.com/u/{avatar_id}?s=128",
                headers={"Accept-Encoding": "identity"},
            ) as response,
        ):
            response.raise_for_status()
            media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if media_type not in AVATAR_MEDIA_TYPES or encoding != "identity":
                raise ConnectorError(_AVATAR_UNAVAILABLE)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > _MAX_AVATAR_BYTES:
                    raise ConnectorError(_AVATAR_UNAVAILABLE)
                body.extend(chunk)
            if not body:
                raise ConnectorError(_AVATAR_UNAVAILABLE)
    except (httpx.HTTPError, TimeoutError):
        raise ConnectorError(_AVATAR_UNAVAILABLE) from None
    return bytes(body), media_type
