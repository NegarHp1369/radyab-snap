import { useQuery } from "@tanstack/react-query";
import { apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

export type Trip = {
  id: number;
  origin: string;
  destination: string;
  ended_at: string;
  vehicle: { model: string; color: string; plate: string };
};

export function useTrips(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
) {
  return useQuery({
    queryKey: [accountId, apiPaths.trips],
    queryFn: ({ signal }) =>
      apiJson<Trip[]>(apiPaths.trips, {
        token,
        signal: AbortSignal.any([signal, sessionSignal]),
      }),
    gcTime: 0,
    networkMode: "always",
  });
}
