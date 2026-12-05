# GitHub

Track commits as `commit` events and opened, merged, and reviewed pull requests as `pull_request`
events. Statquest counts PRs opened by your account, merges of PRs you authored, and reviews you
submitted. Each event includes the repository name. PR events also include their action.

## Set up

1. In GitHub, open **Settings**, then **Developer settings**, **Personal access tokens**,
   and **Fine-grained tokens**.
2. Select **Generate new token**, name it, and choose an expiration. Select the resource owner
   and the repositories you want Statquest to read. For private repositories, grant read access
   to **Contents** and **Pull requests**.
3. Save the token in the Statquest server's `.env` as `STATQUEST_GITHUB_TOKEN` and set
   `STATQUEST_GITHUB_USERNAME` to your GitHub login.
4. If you use `STATQUEST_CONNECTORS`, include `github`. Restart Statquest and sync GitHub
   from the Connectors page.

[GitHub token setup](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token)

Statquest looks back up to 90 days on the first pull, then polls hourly. To change the interval,
set `STATQUEST_GITHUB_INTERVAL_MINUTES`. Later pulls replay one day before the last successful
cursor to account for GitHub's search indexing delay. Stable IDs prevent that overlap from
counting the same activity twice.

## Privacy and troubleshooting

Statquest sends read requests with your token to GitHub's REST API. It stores event IDs, timestamps,
repository names, and PR actions in the local database. Keep the token in the server's environment.

If authorization fails, verify that the token is active and that GitHub has approved it for
the relevant repositories. After a rate-limit error, use the retry time shown on the Connectors
page. If a commit is missing, verify that GitHub links the author to your account and that the
commit is on the repository's default branch. [GitHub commit search](https://docs.github.com/en/rest/search/search#search-commits)
