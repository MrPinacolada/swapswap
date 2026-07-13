import { api, apiForm } from './client'
import type { EventAdminRead, EventStatus } from '../types'

export function listEvents(status?: EventStatus): Promise<EventAdminRead[]> {
  const q = status ? `?status=${status}&limit=50` : '?limit=50'
  return api<EventAdminRead[]>(`/admin/events${q}`)
}

export function getEvent(id: number): Promise<EventAdminRead> {
  return api<EventAdminRead>(`/admin/events/${id}`)
}

export interface EventFormData {
  title: string
  description?: string
  city: string
  address: string
  lat: number
  lon: number
  starts_at: string // ISO
  ends_at: string // ISO
  cover?: File | null
}

function toForm(data: Partial<EventFormData>): FormData {
  const f = new FormData()
  const put = (k: string, v: unknown) => {
    if (v !== undefined && v !== null && v !== '') f.append(k, String(v))
  }
  put('title', data.title)
  put('description', data.description)
  put('city', data.city)
  put('address', data.address)
  put('lat', data.lat)
  put('lon', data.lon)
  put('starts_at', data.starts_at)
  put('ends_at', data.ends_at)
  if (data.cover) f.append('cover', data.cover)
  return f
}

export function createEvent(data: EventFormData): Promise<EventAdminRead> {
  return apiForm<EventAdminRead>('/admin/events', 'POST', toForm(data))
}

export function updateEvent(id: number, data: Partial<EventFormData>): Promise<EventAdminRead> {
  return apiForm<EventAdminRead>(`/admin/events/${id}`, 'PATCH', toForm(data))
}

export function publishEvent(id: number): Promise<EventAdminRead> {
  return api<EventAdminRead>(`/admin/events/${id}/publish`, { method: 'POST' })
}

export function cancelEvent(id: number): Promise<EventAdminRead> {
  return api<EventAdminRead>(`/admin/events/${id}/cancel`, { method: 'POST' })
}

export function deleteEvent(id: number): Promise<void> {
  return api<void>(`/admin/events/${id}`, { method: 'DELETE' })
}

export function getCities(): Promise<string[]> {
  return api<string[]>('/geo/cities')
}
