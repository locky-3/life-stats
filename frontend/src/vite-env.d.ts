/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" serves realistic fixtures instead of calling the backend. */
  readonly VITE_MOCK_API?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
