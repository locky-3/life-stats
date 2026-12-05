# Decision 0002: WakaTime authentication (proposal ws-connectors-a-wakatime-auth)

Accepted 2026-12-05. Hosted WakaTime reads use a personal OAuth token (`waka_tok_…`, sent as Bearer); Wakapi
keeps Basic auth with its API key. Both use the single secret `STATQUEST_WAKATIME_API_KEY`, so no contract
change is needed. ws-devops-docs should describe both credential types in `.env.example` / README.
