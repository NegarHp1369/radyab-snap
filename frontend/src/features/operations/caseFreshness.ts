import { apiJson } from "../../api/client";

export type Assignment = {
  version: number;
  status: string;
  operatorId: number | null;
};

type ListRow = {
  id: number;
  status: string;
  version?: number;
  operator_id?: number | null;
};
type CaseSnapshot = { xmax: bigint; inProgress: Set<bigint> };
type CaseList<Row> = { rows: Row[]; snapshot?: CaseSnapshot };
type Filter = { key: string; status?: string; mine?: number };

export function caseVersion(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function assignment(row: ListRow): Assignment | undefined {
  if (
    !caseVersion(row.version) ||
    (row.operator_id !== null &&
      (!caseVersion(row.operator_id) || row.operator_id === 0))
  )
    return undefined;
  return {
    version: row.version,
    status: row.status,
    operatorId: row.operator_id,
  };
}

export function sameAssignment(a: Assignment, b: Assignment) {
  return a.status === b.status && a.operatorId === b.operatorId;
}

export function acceptsAssignment(next: Assignment, known?: Assignment) {
  return (
    !known ||
    next.version > known.version ||
    (next.version === known.version && sameAssignment(next, known))
  );
}

export function parseCaseSnapshot(value: string): CaseSnapshot {
  const parts = /^(\d{1,20}):(\d{1,20}):((?:\d{1,20}(?:,\d{1,20})*)?)$/.exec(
    value,
  );
  if (!parts) throw new Error("Invalid case snapshot");
  const xmin = BigInt(parts[1]);
  const xmax = BigInt(parts[2]);
  const xids = parts[3] ? parts[3].split(",").map(BigInt) : [];
  if (xmin > xmax || xids.some((id) => id < xmin || id >= xmax))
    throw new Error("Invalid case snapshot");
  return { xmax, inProgress: new Set(xids) };
}

function covers(next: CaseSnapshot, previous: CaseSnapshot) {
  // A later snapshot from this primary cannot put a transaction that was
  // already visible back in progress. xmax alone would miss commits below it.
  return (
    next.xmax >= previous.xmax &&
    ![...next.inProgress].some(
      (id) => id < previous.xmax && !previous.inProgress.has(id),
    )
  );
}

export async function readCaseList<Row extends ListRow>(
  path: string,
  token: string,
  signal: AbortSignal,
): Promise<CaseList<Row>> {
  let snapshot: CaseSnapshot | undefined;
  const rows = await apiJson<Row[]>(path, {
    token,
    signal,
    prefer: "include-case-version",
    onHeaders: (headers) => {
      const value = headers.get("Case-Snapshot");
      if (value !== null) snapshot = parseCaseSnapshot(value);
    },
  });
  return { rows, snapshot };
}

function matches(value: Assignment, filter: Filter) {
  return (
    (filter.status === undefined || value.status === filter.status) &&
    (filter.mine === undefined || value.operatorId === filter.mine)
  );
}

export function createCaseFreshness(session: AbortSignal) {
  // One watermark covers old snapshots even after a filter change or removal
  // of a large number of rows. Row state belongs to the active list and detail.
  let latestSnapshot: CaseSnapshot | undefined;
  let latestFilter: string | undefined;
  let visible = new Map<number, Assignment>();
  let detail: { id: number; value: Assignment; revision: number } | undefined;
  let revision = 0;

  function current(id: number) {
    const row = visible.get(id);
    return detail?.id === id && acceptsAssignment(detail.value, row)
      ? detail.value
      : row;
  }

  function observe(id: number, value: Assignment) {
    const known = current(id);
    if (session.aborted || !acceptsAssignment(value, known)) return false;
    if (detail?.id !== id || value.version > detail.value.version)
      detail = { id, value, revision: ++revision };
    return true;
  }

  function checkList({ rows, snapshot }: CaseList<ListRow>, filter: Filter) {
    if (!Array.isArray(rows)) throw new Error("Invalid case list");
    if (latestSnapshot && (!snapshot || !covers(snapshot, latestSnapshot)))
      throw new Error("Stale case list snapshot");

    const hasVersionedRow =
      snapshot ||
      rows.some(
        (row) => row?.version !== undefined || row?.operator_id !== undefined,
      );
    if (!hasVersionedRow) return;
    const ids = new Set<number>();
    for (const row of rows) {
      if (!caseVersion(row?.id) || row.id === 0 || ids.has(row.id))
        throw new Error("Invalid case list identity");
      ids.add(row.id);
      const next = assignment(row);
      if (
        !next ||
        !matches(next, filter) ||
        !acceptsAssignment(next, current(row.id))
      )
        throw new Error("Invalid or stale case assignment");
    }
    if (
      snapshot &&
      latestSnapshot &&
      latestFilter === filter.key &&
      covers(latestSnapshot, snapshot) &&
      (ids.size !== visible.size || [...ids].some((id) => !visible.has(id)))
    )
      throw new Error("Conflicting membership for the same case snapshot");
  }

  function reconcileList<Row extends ListRow>(
    list: CaseList<Row>,
    previous: Row[],
    startedAt: number,
    filter: Filter,
  ): Row[] {
    session.throwIfAborted();
    checkList(list, filter);
    const nextVisible = new Map<number, Assignment>();
    const rows = list.rows.filter((row) => {
      const value = assignment(row);
      if (value) nextVisible.set(row.id, value);
      const known = current(row.id);
      return (
        value || filter.mine === undefined || !known || matches(known, filter)
      );
    });

    // Detail can advance while a list is in flight. Keep a previously visible
    // matching row through that overlap until a new read confirms membership.
    const selected = detail && detail.revision > startedAt ? detail : undefined;
    const cached = selected && previous.find((row) => row.id === selected.id);
    const cachedAssignment = cached && assignment(cached);
    if (
      selected &&
      cached &&
      cachedAssignment &&
      !nextVisible.has(cached.id) &&
      matches(selected.value, filter) &&
      sameAssignment(cachedAssignment, selected.value)
    ) {
      rows.push({ ...cached, version: selected.value.version });
    }

    visible = nextVisible;
    latestFilter = filter.key;
    if (list.snapshot) latestSnapshot = list.snapshot;
    return rows;
  }

  function legacyMineConflict(list: CaseList<ListRow>, filter: Filter) {
    if (list.snapshot || filter.mine === undefined || !detail) return undefined;
    const id = detail.id;
    const row = list.rows.find((item) => item.id === id);
    return row && !assignment(row) && !matches(detail.value, filter)
      ? id
      : undefined;
  }

  return {
    observe,
    checkList,
    reconcileList,
    current,
    legacyMineConflict,
    revision: () => revision,
  };
}

export type CaseFreshness = ReturnType<typeof createCaseFreshness>;
