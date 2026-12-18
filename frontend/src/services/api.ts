const API_URL = '' // relative: same origin in deploy, Vite proxy in dev
export async function getPayments() {
    const response = await fetch(`${API_URL}/api/payments`)

    if(!response.ok) {
        throw new Error('Failed to fetch payments')
    }

    return response.json()
}
