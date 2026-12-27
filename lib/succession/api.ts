import type { Snapshot } from '@/lib/planner/types';
import type { Analysis, CorpResult, Family, RuleRow, StoppingResult } from './types';

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api/succession/${path}`, { ...init, cache: 'no-store' });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body?.detail;
    const text = Array.isArray(detail)
      ? detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join(' > ')}: ${d.msg}`).join('\n')
      : detail;
    throw new Error(text || `요청이 실패했습니다 (${res.status})`);
  }
  return res.json();
}
const post = <T>(path: string, body: unknown) =>
  call<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const getDemo = (which: string) => call<Family>(which === 'corporate' ? 'demo?kind=corporate' : `demo?growth=${which}`);
export interface LawStatus {
  configured: boolean;
  report: { checked_at: string; laws: { law: string; effective: string; rules: string[]; upcoming: { effective: string; rules: string[] }[] }[] } | null;
}
export const getLawStatus = () => call<LawStatus>('law-status');
export const getSnapshot = (family: Family) => post<Snapshot>('snapshot', family);
export const getRules = () => call<RuleRow[]>('rules');
export const runStopping = (x: unknown) => post<StoppingResult>('stopping', x);
export const runCorporate = (x: unknown) => post<CorpResult>('corporate', x);
export const reportUrl = (job: string) => `/api/succession/jobs/${job}/report.pdf`;

export interface RunOptions { depth: 'quick' | 'standard'; law_mode: 'current' | 'promulgated'; tax_tolerance: number }

export async function runAnalysis(
  family: Family, opt: RunOptions, onStage: (s: string) => void, signal: AbortSignal,
): Promise<{ job: string; result: Analysis }> {
  const { job_id } = await post<{ job_id: string }>('analyze', { family, paths: opt.depth === 'quick' ? 1000 : 4000, ...opt });
  for (;;) {
    await new Promise((r) => setTimeout(r, 1200));
    if (signal.aborted) throw new DOMException('취소', 'AbortError');
    const j = await call<{ status: string; stage: string; error: string | null; result: Analysis | null }>(`jobs/${job_id}`);
    if (j.status === 'error') throw new Error(j.error ?? '계산 오류');
    if (j.status === 'done' && j.result) return { job: job_id, result: j.result };
    onStage(j.stage);
  }
}
