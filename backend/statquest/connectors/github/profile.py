"""Read the account's canonical activity calendar without changing ingest state."""

from datetime import date

import httpx
from pydantic import BaseModel

from statquest.api.schemas import GitHubContributionDay, GitHubProfile, GitHubRepository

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
    nameWithOwner: str
    isPrivate: bool


class _Day(BaseModel):
    date: date
    contributionCount: int


class _Week(BaseModel):
    contributionDays: list[_Day]


class _Calendar(BaseModel):
    totalContributions: int
    weeks: list[_Week]


class _Collection(BaseModel):
    contributionCalendar: _Calendar


class _Repositories(BaseModel):
    nodes: list[_Repository | None]


class _User(BaseModel):
    login: str
    name: str | None = None
    databaseId: int | None = None
    repositories: _Repositories | None = None
    contributionsCollection: _Collection | None = None


async def get_profile(login: str, token: str) -> GitHubProfile:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            "https://api.github.com/graphql",
            headers={"Authorization": f"Bearer {token}"},
            json={"query": _QUERY, "variables": {"login": login}},
        )
        response.raise_for_status()
    payload = response.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    user = _User.model_validate(data.get("user") if isinstance(data, dict) else None)
    calendar = user.contributionsCollection.contributionCalendar if user.contributionsCollection else None
    repositories = user.repositories.nodes if user.repositories else []
    return GitHubProfile(
        login=user.login,
        name=user.name,
        avatar_id=user.databaseId,
        repositories=[
            GitHubRepository(name=repo.nameWithOwner, private=repo.isPrivate)
            for repo in repositories
            if repo is not None
        ],
        total_contributions=calendar.totalContributions if calendar else None,
        days=[
            GitHubContributionDay(day=day.date, count=day.contributionCount)
            for week in calendar.weeks
            for day in week.contributionDays
        ]
        if calendar
        else [],
    )
