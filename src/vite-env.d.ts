/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** API Gateway HTTP API base URL printed by deploy_backend.py (no trailing slash). */
  readonly VITE_API_URL?: string;
  /** Legacy alias, still accepted. */
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
