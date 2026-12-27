import { QueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api";

/** Shared TanStack Query client defaults for the workbench. */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (failureCount, error) => {
          // 4xx (including 401/503 provider errors) are deterministic — don't retry.
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
            return false;
          }
          return failureCount < 1;
        },
      },
      mutations: {
        retry: false,
      },
    },
  });
}
