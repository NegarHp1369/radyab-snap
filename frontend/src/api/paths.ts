// Paths only. Pass filters via URLSearchParams, never put a token in a URL.
export const apiBase = "/api/v1";
const caseDetail = (caseId: number) => `${apiBase}/cases/${caseId}`;

export const apiPaths = {
  health: `${apiBase}/health`,
  ready: `${apiBase}/ready`,
  login: `${apiBase}/auth/login`,
  logout: `${apiBase}/auth/logout`, // POST with only the current bearer token.
  me: `${apiBase}/me`, // The bearer token identifies the account. No user ID in the URL.
  trips: `${apiBase}/trips`, // GET for the current passenger, without a passenger_id filter.

  cases: `${apiBase}/cases`,
  caseDetail,
  messages: (caseId: number) => `${caseDetail(caseId)}/messages`,
  // Use the passenger message ID, with one Idempotency-Key per generation attempt.
  retryReply: (caseId: number, messageId: number) =>
    `${caseDetail(caseId)}/messages/${messageId}/retry`,
  stream: (caseId: number) => `${caseDetail(caseId)}/stream`,
  cancelStream: (caseId: number) => `${caseDetail(caseId)}/stream/cancel`,
  operators: `${apiBase}/operators`,
  requestOperator: (caseId: number) => `${caseDetail(caseId)}/request-operator`,
  accept: (caseId: number) => `${caseDetail(caseId)}/accept`,
  transfer: (caseId: number) => `${caseDetail(caseId)}/transfer`,
  notes: (caseId: number) => `${caseDetail(caseId)}/notes`,

  vehicles: `${apiBase}/vehicles`,
  driverReports: `${apiBase}/driver-reports`,
  driverReport: (reportId: number) => `${apiBase}/driver-reports/${reportId}`,
  items: `${apiBase}/items`,
  item: (itemId: number) => `${apiBase}/items/${itemId}`,
  matches: (itemId: number) => `${apiBase}/items/${itemId}/matches`,
  mergeItem: (itemId: number) => `${apiBase}/items/${itemId}/merge`,
  reserveItem: (itemId: number) => `${apiBase}/items/${itemId}/reservations`,
  cancelReservation: (reservationId: number) =>
    `${apiBase}/reservations/${reservationId}/cancel`,
  deliver: (reservationId: number) =>
    `${apiBase}/reservations/${reservationId}/deliver`,
  closeCase: (caseId: number) => `${caseDetail(caseId)}/close`,
  events: (caseId: number) => `${caseDetail(caseId)}/events`,

  summaries: (caseId: number) => `${caseDetail(caseId)}/summaries`,
  summary: (aiRequestId: number) => `${apiBase}/summaries/${aiRequestId}`,
} as const;
