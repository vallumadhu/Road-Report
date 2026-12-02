import "../styles/mappage.css"

import { useEffect, useState } from 'react'
import {Link} from 'react-router-dom'
import PotholeMap from '../components/PotholeMap.jsx'

const API = 'https://road-report-1.onrender.com/api'

const getreports = async () => {
    try {
        await fetch(`${API}/health`)
    } catch (error) {
        console.warn('Health check failed:', error)
    }

    try {
        const response = await fetch(`${API}/get_potholes`)
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`)
        }
        const data = await response.json()
        console.log('Fetched reports:', data)
        return data["reports"]
    } catch (error) {
        console.error('Error fetching reports:', error)
        throw error
    }
}

export default function MapPage() {
    const [potholes, setPotholes] = useState([])

    useEffect(() => {
        const refresh = () => getreports().then(setPotholes).catch(console.error)
        refresh()
        window.addEventListener('focus', refresh)
        return () => window.removeEventListener('focus', refresh)
    }, [])
    return (
        <div style={{ width: '100vw', height: '100vh' }}>
            <PotholeMap potholes={potholes} />
            <Link to="/upload" className="upload-button">
                Upload Pothole Report
            </Link>
        </div>
    )
}
