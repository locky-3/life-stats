# Statquest macOS Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to execute and verify the tasks.

**Goal:** Build a native macOS app with a neutral analytics interface for GitHub, Spotify and Apple Health.

**Architecture:** A SwiftUI client uses the local Docker API. Add source-scoped daily data and a GitHub profile read to the backend without changing the existing dashboard or its API. Keep provider credentials on the server.

**Tech Stack:** SwiftPM, SwiftUI, Swift Charts, URLSession, FastAPI, DuckDB.

**Spec:** [Native macOS design](../specs/2026-12-05-native-macos-design.md)

## Backend
- [ ] Define source-aware daily metrics with the server time zone and metric day anchors; verify that an overnight sleep and an event from another source are treated correctly.
- [ ] Expose the configured GitHub profile, repositories and daily calendar through GitHub GraphQL; validate the normalized response, prevent credential exposure, and keep failures independent from event sync.

## Native app
- [ ] Implement the typed API client for health, connectors, timelines, daily data and profiles. Check JSON decoding and loopback routing.
- [ ] Build the sidebar, overview, three source views and settings. Differentiate offline, demo, unconfigured, empty and failed states. Refresh pull data only after the accepted run finishes.
- [ ] Bundle a local macOS app through a reproducible script and document the installation and Apple Health workflows.

## Verification
- [ ] Run backend lint, type checks and tests, Swift tests and a release build.
- [ ] Start an isolated Docker demo and smoke-test its API against the packaged app. Keep live-source verification separate.
