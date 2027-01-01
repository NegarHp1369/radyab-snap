import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

export type ItemKind =
  "earbud_case" | "wallet" | "phone" | "bag" | "keys" | "other";

export const itemKindLabels: Record<ItemKind, string> = {
  earbud_case: "کیس هندزفری",
  wallet: "کیف پول",
  phone: "گوشی موبایل",
  bag: "کیف یا کوله‌پشتی",
  keys: "دسته‌کلید",
  other: "سایر",
};

export type Vehicle = {
  id: number;
  plate: string;
  model: string;
  color: string;
};

export type DriverReportInput = {
  vehicle_id: number;
  kind: ItemKind;
  description: string;
  found_location: string;
  found_at: string;
  private_mark: string;
};

export type DriverReportUpdateInput = Omit<DriverReportInput, "private_mark">;

export type DriverReportUpdateResult = Omit<
  DriverReportResult,
  "recorded_by" | "private_mark"
>;

export type DriverReportResult = {
  id: number;
  tracking_code: string;
  item_id: number;
  vehicle_id: number;
  recorded_by: number;
  kind: ItemKind;
  description: string;
  found_location: string;
  found_at: string;
  private_mark: string;
  created_at: string;
  updated_at: string;
  vehicle: Vehicle;
};

export function useVehicles(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
) {
  return useQuery({
    queryKey: [accountId, apiPaths.vehicles],
    queryFn: ({ signal }) =>
      apiJson<Vehicle[]>(apiPaths.vehicles, {
        token,
        signal: AbortSignal.any([signal, sessionSignal]),
      }),
    gcTime: 0,
    networkMode: "always",
  });
}

export function useCreateDriverReport(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: DriverReportInput) =>
      apiJson<DriverReportResult>(apiPaths.driverReports, {
        method: "POST",
        body,
        token,
        signal: sessionSignal,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: [accountId, apiPaths.items],
      });
    },
    networkMode: "always",
  });
}

export function useUpdateDriverReport(
  accountId: number,
  token: string,
  sessionSignal: AbortSignal,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      reportId,
      body,
    }: {
      reportId: number;
      body: DriverReportUpdateInput;
    }) =>
      apiJson<DriverReportUpdateResult>(apiPaths.driverReport(reportId), {
        method: "PATCH",
        body,
        token,
        signal: sessionSignal,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: [accountId, apiPaths.items],
      });
      void queryClient.invalidateQueries({
        predicate: (query) =>
          query.queryKey[0] === accountId &&
          typeof query.queryKey[1] === "string" &&
          query.queryKey[1].startsWith(`${apiPaths.items}/`),
      });
    },
    networkMode: "always",
  });
}
