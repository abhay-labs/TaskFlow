import { apiUrl, fetchJson } from "@/services/api-client";
import type {
  FoundationStatusResponse,
  LivenessResponse,
  ReadinessResponse,
} from "@/types/foundation";

export const foundationService = {
  getLiveness: () => fetchJson<LivenessResponse>("/health/live"),
  getReadiness: () => fetchJson<ReadinessResponse>("/health/ready"),
  getStatus: () => fetchJson<FoundationStatusResponse>(apiUrl("/foundation/status")),
};
