const API_URL = '' // relative: same origin in deploy, Vite proxy in dev

export async function getAuditLogs() {
  const response = await fetch(`${API_URL}/api/audit-logs`)

  if (!response.ok) {
    throw new Error('Failed to fetch audit logs')
  }

  return response.json()
}
