/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" serves realistic fixtures instead of calling the backend. */
  readonly VITE_MOCK_API?: string;
  /** Base URL for repo-relative connector docs links (default: the project's GitHub tree). */
  readonly VITE_DOCS_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
