const API_URL = 'http://127.0.0.1:8000'
export async function getPayments() {
    const response = await fetch(`${API_URL}/api/payments`)

    if(!response.ok) {
        throw new Error('Failed to fetch payments')
    }

    return response.json()
}
