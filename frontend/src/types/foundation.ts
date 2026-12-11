export interface LivenessResponse {
  status: string;
  service: string;
  env: string;
}

export interface ReadinessResponse {
  status: string;
  service: string;
  env: string;
  checks: {
    database: string;
    redis: string;
    storage: string;
  };
}

export interface FoundationStatusResponse {
  service: string;
  version: string;
  env: string;
  auth_modes: {
    local_password: boolean;
    oidc_ready: boolean;
    oidc_enabled: boolean;
    oidc_provider?: string | null;
  };
  storage_backend: string;
}
