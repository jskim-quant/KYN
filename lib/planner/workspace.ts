import type { SupabaseClient } from '@supabase/supabase-js';
import type { Family } from '@/lib/succession/types';
import type { Check } from './checklist';
import type { Selection } from './types';

export type Role = 'owner' | 'editor' | 'viewer' | 'tax_professional' | 'reviewer';
export type Kind = 'comment' | 'request' | 'withdraw' | 'check_ok' | 'check_issue' | 'approve' | 'reject';
export type State = 'draft' | 'requested' | 'approved' | 'rejected';
export const ROLE: Record<Role, string> = { owner: '관리자', editor: '편집자', viewer: '보기만', tax_professional: '세무 전문가', reviewer: '검토자' };
export const ROLE_HELP: Record<Exclude<Role, 'owner'>, string> = {
  editor: '가족·자산을 고치고 검토를 요청해요', viewer: '보기만 해요', tax_professional: '점검하고 승인하거나 돌려보내요. 새 버전도 만들어요', reviewer: '점검하고 승인하거나 돌려보내요',
};
export const STATE: Record<State, string> = { draft: '승인 전', requested: '검토 중 (승인 전)', approved: '승인함', rejected: '돌려보냄' };

export interface Payload { selection: Selection; checklist: Check[]; family?: Family; meta: { engine: string; scenario: string; base_year: number } }
export interface Version { id: string; no: number; title: string; payload: Payload; content_hash: string; created_by: string; author_name: string; author_role: Role; created_at: string }
export interface Event { id: number; version_id: string; kind: Kind; item: string | null; body: string; author: string; author_name: string; author_role: Role; created_at: string }
export interface Person { user_id: string; name: string; role: Role }
export interface Share { id: string; version_id: string; expires_at: string; revoked_at: string | null; opened: number }
export interface Shared { no: number; title: string; payload: Payload; content_hash: string; created_at: string; author_name: string; expires_at: string; state: State; decision: Pick<Event, 'kind' | 'body' | 'author_name' | 'author_role' | 'created_at'> | null }

export const stateOf = (events: Event[]): State => {
  const last = [...events].reverse().find((e) => ['request', 'withdraw', 'approve', 'reject'].includes(e.kind));
  return last ? ({ request: 'requested', approve: 'approved', reject: 'rejected' } as Partial<Record<Kind, State>>)[last.kind] ?? 'draft' : 'draft';
};
export const checkOf = (events: Event[], key: string): Event | undefined => [...events].reverse().find((e) => e.item === key && (e.kind === 'check_ok' || e.kind === 'check_issue'));
export const canSave = (r: Role | null) => !!r && ['owner', 'editor', 'tax_professional'].includes(r);
export const judges = (r: Role | null) => r === 'tax_professional' || r === 'reviewer';

/** 할 수 없으면 이유를 돌려준다. 데이터베이스의 add_review와 같은 규칙이며, 실제로 막는 쪽은 데이터베이스다. */
export function blocked(v: Pick<Version, 'created_by' | 'payload'>, events: Event[], me: { id: string; role: Role | null }, kind: Kind, item: string | null = null, body = ''): string | null {
  const st = stateOf(events), r = me.role;
  if (!r) return '이 버전을 볼 권한이 없어요';
  if (kind === 'comment') return r === 'viewer' ? '보기 권한으로는 의견을 남길 수 없어요' : body.trim() ? null : '의견을 적어 주세요';
  if (kind === 'request') return !canSave(r) ? '검토를 요청할 권한이 없어요' : st !== 'draft' ? '이미 검토 중이거나 끝난 버전이에요' : null;
  if (kind === 'withdraw') return (r === 'owner' || r === 'editor') && st === 'requested' ? null : '취소할 수 있는 요청이 없어요';
  if (!judges(r)) return '세무 전문가나 검토자만 할 수 있어요';
  if (st !== 'requested') return '검토를 요청한 버전만 다룰 수 있어요';
  if (v.created_by === me.id) return '자기가 만든 버전은 스스로 검토할 수 없어요';
  if (kind.startsWith('check') && !v.payload.checklist?.some((c) => c.key === item)) return '점검표에 없는 항목이에요';
  if ((kind === 'check_issue' || kind === 'reject') && !body.trim()) return '이유를 적어 주세요';
  if (kind === 'approve') {
    if (!Array.isArray(v.payload.checklist)) return '점검표가 없는 버전은 승인할 수 없어요';
    const left = v.payload.checklist.filter((c) => checkOf(events, c.key)?.kind !== 'check_ok').length;
    if (left) return `아직 확인하지 않았거나 문제가 있는 항목이 ${left}개 있어요`;
  }
  return null;
}

/** 내용이 같은지 볼 때 쓰는 값. 완료 표시는 계획의 내용이 아니므로 뺀다. */
export const samePlan = (a: Selection, b: Selection) => { const k = ({ progress: _p, chosen_at: _c, ...x }: Selection) => stable(x); return k(a) === k(b); };
const stable = (x: unknown): string => (Array.isArray(x) ? `[${x.map(stable).join()}]` : x && typeof x === 'object' ? `{${Object.keys(x).sort().filter((k) => (x as Record<string, unknown>)[k] !== undefined).map((k) => `${k}:${stable((x as Record<string, unknown>)[k])}`).join()}}` : JSON.stringify(x));

export interface Store {
  mode: 'account' | 'demo';
  me(): Promise<{ id: string; role: Role | null }>;
  versions(): Promise<Version[]>;
  events(): Promise<Event[]>;
  save(title: string, payload: Payload): Promise<string>;
  add(versionId: string, kind: Kind, item?: string | null, body?: string): Promise<void>;
}
const fail = (e: { message?: string; code?: string } | null) => {
  if (!e) return;
  if (['42P01', 'PGRST205', 'PGRST202', '42883'].includes(e.code ?? '')) throw new NotReady();
  throw new Error(e.code === 'P0001' ? e.message : '저장하지 못했어요. 연결을 확인하고 다시 시도해 주세요.');
};
export class NotReady extends Error { constructor() { super('검토 기능을 담을 표가 아직 없어요'); } }
/** 함수 하나를 부르고, 표가 없으면 NotReady를 던진다 */
export async function rpc<T>(db: SupabaseClient, name: string, args: Record<string, unknown> = {}): Promise<T> { const { data, error } = await db.rpc(name, args); fail(error); return data as T; }

export function accountStore(db: SupabaseClient, fid: string): Store {
  const rows = async <T,>(table: string, order: string) => { const { data, error } = await db.from(table).select('*').eq('family_id', fid).order(order); fail(error); return (data ?? []) as T[]; };
  return {
    mode: 'account',
    me: async () => { const [{ data }, role] = await Promise.all([db.auth.getUser(), rpc<Role | null>(db, 'workspace_role', { fid })]); return { id: data.user?.id ?? '', role }; },
    versions: () => rows<Version>('plan_versions', 'no'), events: () => rows<Event>('review_events', 'id'),
    save: (title, payload) => rpc<string>(db, 'save_version', { fid, v_title: title, v_payload: payload }),
    add: async (vid, v_kind, v_item = null, v_body = '') => { await rpc(db, 'add_review', { vid, v_kind, v_item, v_body }); },
  };
}

/** 예시 화면용. 새로고침하면 사라지고 아무 데도 보내지 않는다. 규칙은 실제와 같다. */
const CAST: Record<'family' | 'pro', { id: string; role: Role; name: string }> = { family: { id: 'demo-family', role: 'owner', name: '가족 (예시)' }, pro: { id: 'demo-pro', role: 'tax_professional', name: '세무 전문가 (예시)' } };
export class DemoStore implements Store {
  mode = 'demo' as const;
  who: 'family' | 'pro' = 'family';
  private v: Version[] = [];
  private e: Event[] = [];
  me = async () => CAST[this.who];
  versions = async () => [...this.v];
  events = async () => [...this.e];
  async save(title: string, payload: Payload) {
    const id = `demo-${this.v.length + 1}`, c = CAST[this.who];
    this.v.push({ id, no: this.v.length + 1, title, payload: structuredClone(payload), content_hash: '', created_by: c.id, author_name: c.name, author_role: c.role, created_at: new Date().toISOString() });
    return id;
  }
  async add(vid: string, kind: Kind, item: string | null = null, body = '') {
    const v = this.v.find((x) => x.id === vid)!, c = CAST[this.who];
    const no = blocked(v, this.e.filter((x) => x.version_id === vid), c, kind, item, body);
    if (no) throw new Error(no);
    this.e.push({ id: this.e.length + 1, version_id: vid, kind, item, body: body.trim(), author: c.id, author_name: c.name, author_role: c.role, created_at: new Date().toISOString() });
  }
}
