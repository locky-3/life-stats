/** curl example for a PUSH connector. Uses the env var name, never a token value. */
export function curlExample(pushUrl: string): string {
  return [
    `curl -X POST "${pushUrl}" \\`,
    `  -H "Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '{"events":[{"kind":"mood","value":4}]}'`,
  ].join("\n");
}

/** Resolve an API-relative push URL against the current origin. */
export function absoluteUrl(path: string, origin: string = window.location.origin): string {
  try {
    return new URL(path, origin).toString();
  } catch {
    return path;
  }
}
