/** Authorization failures and invalid recordings must reach the operator. */
export function canUseDownloadedHistory(error: unknown): boolean {
  if (error instanceof TypeError) return true
  if (error instanceof DOMException && error.name === 'TimeoutError') return true
  const status = (error as { status?: number } | null)?.status
  return status === 502 || status === 503 || status === 504
}
