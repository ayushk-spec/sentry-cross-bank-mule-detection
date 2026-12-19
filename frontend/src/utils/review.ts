import { CircleCheck, CircleDot, Clock3, Eye, FilePlus2, FileText, type LucideIcon, RotateCcw, ShieldAlert, SignalHigh, Download } from 'lucide-react';
import type { AuditEventType, ReviewPriority, ReviewStatus } from '../types/review';
import { label } from './detection';

export const STATUS_META: Record<ReviewStatus, { label: string; icon: LucideIcon; tone: string }> = {
  PENDING: { label: 'Pending', icon: Clock3, tone: 'pending' },
  UNDER_REVIEW: { label: 'Under review', icon: Eye, tone: 'review' },
  DISMISSED: { label: 'Dismissed', icon: CircleCheck, tone: 'dismissed' },
  ESCALATED: { label: 'Escalated', icon: ShieldAlert, tone: 'escalated' },
  REOPENED: { label: 'Reopened', icon: RotateCcw, tone: 'reopened' },
};

export const PRIORITY_LABELS: Record<ReviewPriority, string> = { LOW: 'Low', MEDIUM: 'Medium', HIGH: 'High', CRITICAL: 'Critical' };

export const EVENT_META: Record<AuditEventType, { label: string; icon: LucideIcon }> = {
  CASE_CREATED: { label: 'Case created', icon: FilePlus2 },
  REVIEW_STARTED: { label: 'Review started', icon: Eye },
  CASE_DISMISSED: { label: 'Alert dismissed', icon: CircleCheck },
  CASE_ESCALATED: { label: 'Case escalated', icon: ShieldAlert },
  CASE_REOPENED: { label: 'Case reopened', icon: RotateCcw },
  NOTE_ADDED: { label: 'Note added', icon: FileText },
  PRIORITY_CHANGED: { label: 'Priority changed', icon: SignalHigh },
  REPORT_EXPORTED: { label: 'Report exported', icon: Download },
};

export const statusLabel = (status: ReviewStatus | null | undefined) => status ? STATUS_META[status]?.label ?? label(status.toLowerCase()) : '—';
export const eventLabel = (type: string) => EVENT_META[type as AuditEventType]?.label ?? label(type.toLowerCase());
export const eventIcon = (type: string) => EVENT_META[type as AuditEventType]?.icon ?? CircleDot;

const stamp = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' });
const shortStamp = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

/** Review and audit timestamps are UTC from the server; show them in the viewer's time zone. */
export function formatReviewTime(value: string | null | undefined, short = false) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : (short ? shortStamp : stamp).format(date);
}

/** Reason codes come back from the catalogue with labels; fall back to a readable code. */
export function reasonText(code: string | null | undefined, labels?: Map<string, string>) {
  if (!code) return '—';
  return labels?.get(code) ?? label(code.toLowerCase());
}

/** A date input (YYYY-MM-DD, viewer's day) as the UTC instant the day starts or ends. */
export function dayBoundary(day: string, end: boolean) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return undefined;
  const date = new Date(`${day}T${end ? '23:59:59.999' : '00:00:00'}`);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

export function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.rel = 'noopener';
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
