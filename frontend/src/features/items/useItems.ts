import { useQuery } from "@tanstack/react-query";
import { apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { ItemKind, Vehicle } from "./useDriverReports";

export type ItemStatus = "available" | "reserved" | "delivered";

export const itemStatusLabels: Record<ItemStatus, string> = {
  available: "آزاد",
  reserved: "رزروشده",
  delivered: "تحویل‌شده",
};

export type ItemReport = {
  id: number;
  tracking_code: string;
  item_id: number;
  kind: ItemKind;
  description: string;
  found_location: string;
  found_at: string;
  created_at: string;
  vehicle: Vehicle;
};

export type ItemReportDetail = ItemReport & {
  private_mark: string;
};

export type ItemSummary = {
  id: number;
  status: ItemStatus;
  item_ids: number[];
  reports: ItemReport[];
};

export type ActiveReservation = {
  reservation_id: number;
  case_id: number;
  tracking_code: string;
};

export type ItemDetail = {
  id: number;
  status: ItemStatus;
  item_ids: number[];
  reports: ItemReportDetail[];
  active_reservation: ActiveReservation | null;
};

export type ItemMatch = {
  case_id: number;
  tracking_code: string;
  kind: ItemKind;
  vehicle: Vehicle;
  trip_ended_at: string;
  passenger_text: string;
  report_codes: string[];
  reason: string;
};

export function useItemMatches(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
  itemId: number,
) {
  const path = apiPaths.matches(itemId);
  return useQuery({
    queryKey: [accountId, path],
    refetchOnReconnect: true,
    queryFn: ({ signal }) =>
      apiJson<ItemMatch[]>(path, {
        token,
        signal: AbortSignal.any([signal, sessionSignal]),
      }),
    gcTime: 0,
    networkMode: "always",
  });
}

export type ItemFilters = {
  trackingCode: string;
  vehicleId: string;
  kind: ItemKind | "";
  status: ItemStatus | "";
};

export const emptyItemFilters: ItemFilters = {
  trackingCode: "",
  vehicleId: "",
  kind: "",
  status: "",
};

export function itemSearchParams(filters: ItemFilters): URLSearchParams {
  const params = new URLSearchParams();
  const code = filters.trackingCode.trim();
  if (code) params.set("tracking_code", code);
  if (filters.vehicleId) params.set("vehicle_id", filters.vehicleId);
  if (filters.kind) params.set("kind", filters.kind);
  if (filters.status) params.set("status", filters.status);
  return params;
}

export function useItems(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
  filters: ItemFilters,
) {
  const search = itemSearchParams(filters).toString();
  const path = search ? `${apiPaths.items}?${search}` : apiPaths.items;
  return useQuery({
    queryKey: [accountId, apiPaths.items, search],
    refetchOnReconnect: true,
    queryFn: ({ signal }) =>
      apiJson<ItemSummary[]>(path, {
        token,
        signal: AbortSignal.any([signal, sessionSignal]),
      }),
    gcTime: 0,
    networkMode: "always",
  });
}

export function useItem(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
  itemId: number | null,
) {
  return useQuery<ItemDetail>({
    queryKey: [
      accountId,
      itemId === null ? apiPaths.items : apiPaths.item(itemId),
    ],
    enabled: itemId !== null,
    // Recover the authoritative state after an offline write or a failed poll.
    refetchOnReconnect: true,
    refetchInterval: (query) =>
      query.state.data?.status === "reserved" && !query.state.error
        ? 2000
        : false,
    queryFn: ({ signal }) =>
      apiJson<ItemDetail>(apiPaths.item(itemId!), {
        token,
        signal: AbortSignal.any([
          signal,
          sessionSignal,
          AbortSignal.timeout(12000),
        ]),
      }),
    gcTime: 0,
    networkMode: "always",
  });
}
