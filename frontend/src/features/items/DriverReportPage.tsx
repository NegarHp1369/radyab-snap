import { DriverReportForm } from "./DriverReportForm";

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
  onBack: () => void;
};

export function DriverReportPage({
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
  onBack,
}: Props) {
  return (
    <section className="mt-6">
      <button
        type="button"
        onClick={onBack}
        className="cursor-pointer rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
      >
        بازگشت به صفحهٔ اصلی
      </button>
      <DriverReportForm
        accountId={accountId}
        token={token}
        sessionSignal={sessionSignal}
        onReauthenticate={onReauthenticate}
      />
    </section>
  );
}
