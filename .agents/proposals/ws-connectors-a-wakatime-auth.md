# Clarify hosted WakaTime authentication

## Problem

The workstream brief calls for Basic authentication with a WakaTime API key. The current WakaTime
documentation explains that its hosted API keys allow writes for editor plugins and that integrations
reading personal summaries should use a personal OAuth token. Wakapi still supports reading with a
Basic API key.

[WakaTime API authentication](https://wakatime.com/developers#authentication)

## Proposed change

Update the workstream brief and shared WakaTime setup instructions to specify OAuth Bearer tokens
for hosted reads and Basic API keys for Wakapi. Keep the existing secret environment variable
`STATQUEST_WAKATIME_API_KEY` for both. The connector already sends credentials beginning with
`waka_tok_` as Bearer tokens and sends other credentials with documented Basic encoding.

## Workstream impact

The setting remains one required secret and keeps the same name for core and frontend discovery.
The deployment example and connector catalog can update the setting description to cover both
credential types.
