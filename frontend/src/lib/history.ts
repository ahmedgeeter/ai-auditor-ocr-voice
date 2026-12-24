import type { DocumentReport } from './api';

const KEY = 'auditHistory';
const MAX_ENTRIES = 10;

export interface HistoryEntry {
  id: number;
  date: string;
  report: DocumentReport;
}

/** Reports kept in this browser, newest first. Unreadable storage counts as empty. */
export function loadHistory(): HistoryEntry[] {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(saved) ? saved.filter((entry) => entry?.report) : [];
  } catch {
    return [];
  }
}

export function saveReport(report: DocumentReport): void {
  const history = loadHistory();
  const fingerprint = JSON.stringify(report);
  if (history[0] && JSON.stringify(history[0].report) === fingerprint) return;
  history.unshift({ id: Date.now(), date: new Date().toISOString(), report });
  try {
    localStorage.setItem(KEY, JSON.stringify(history.slice(0, MAX_ENTRIES)));
  } catch {
    // Storage is full or blocked: the report still shows, it is just not kept.
  }
}
