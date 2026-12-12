import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function timeAgo(iso: string): string {
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  const s = Math.max(1, Math.floor((Date.now() - d.getTime()) / 1000))
  if (s < 60) return 'just now'
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  const days = Math.floor(h / 24)
  if (days < 7) return `${days}d ago`
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
}

export function formatTime(iso: string): string {
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join('')
}

export const usd = (n: number) => (n < 0.01 && n > 0 ? '<$0.01' : `$${n.toFixed(2)}`)

export const ROLE_LABEL: Record<string, string> = {
  requester: 'Requester',
  pm: 'Product manager',
  engineer: 'Engineer',
  approver: 'Approver',
  compliance: 'Compliance',
  admin: 'Admin',
}

export const STAGE_LABEL: Record<string, string> = {
  intake: 'Understanding',
  classifying: 'Classifying',
  investigating: 'Investigating',
  fixing: 'Fixing',
  product: 'Shaping PRD',
  awaiting_approval: 'Awaiting approval',
  tracking: 'Tracking delivery',
  validating: 'Validating',
  resolved: 'Resolved',
  escalated: 'Escalated',
  closed: 'Closed',
}

export const TYPE_LABEL: Record<string, string> = {
  unknown: 'Unclassified',
  bug: 'Bug',
  feature: 'New feature',
  enhancement: 'Enhancement',
  config: 'Config / ops',
  duplicate: 'Duplicate',
}
