/** 내려받은 자료 파일. 암호를 걸면 이 브라우저 안에서 AES-256-GCM으로 잠그고, 암호는 어디에도 보내거나 남기지 않는다. */
import type { Family } from '@/lib/succession/types';
import type { Saved, Selection } from './types';

const ROUNDS = 600_000; // PBKDF2-HMAC-SHA256
const b64 = (x: Uint8Array) => { let s = ''; for (let i = 0; i < x.length; i += 8192) s += String.fromCharCode(...Array.from(x.subarray(i, i + 8192))); return btoa(s); };
const raw = (x: string) => Uint8Array.from(atob(x), (c) => c.charCodeAt(0));
interface Locked { kyn_locked: 1; kdf: 'PBKDF2-SHA256'; rounds: number; salt: string; iv: string; data: string }

/** 암호 기능은 https나 localhost로 열었을 때만 브라우저가 내준다 */
export const canLock = () => typeof crypto !== 'undefined' && !!crypto.subtle;
async function keyOf(password: string, salt: Uint8Array<ArrayBuffer>, rounds: number) {
  const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(password.normalize('NFC')), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: rounds }, base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
}
export async function lock(text: string, password: string): Promise<string> {
  const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await keyOf(password, salt, ROUNDS), new TextEncoder().encode(text));
  return JSON.stringify({ kyn_locked: 1, kdf: 'PBKDF2-SHA256', rounds: ROUNDS, salt: b64(salt), iv: b64(iv), data: b64(new Uint8Array(data)) } satisfies Locked);
}
const parse = (text: string) => { try { return JSON.parse(text); } catch { throw new Error('KYN에서 내려받은 파일이 아니에요.'); } };
export const isLocked = (text: string): boolean => { try { return JSON.parse(text)?.kyn_locked === 1; } catch { return false; } };
export async function unlock(text: string, password: string): Promise<string> {
  const x = parse(text) as Locked;
  if (!canLock()) throw new Error('암호가 걸린 파일은 https나 localhost 주소에서만 열 수 있어요.');
  if (!(x.rounds >= 100_000 && x.rounds <= 5_000_000)) throw new Error('파일이 망가졌어요.');
  try {
    return new TextDecoder().decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: raw(x.iv) }, await keyOf(password, raw(x.salt), x.rounds), raw(x.data)));
  } catch { throw new Error('암호가 다르거나 파일이 망가졌어요.'); }
}

/** 되돌릴 수 있는 것은 가족·자산과 고른 방법뿐이다. 검토 기록과 승인은 다시 만들어 넣을 수 없다. */
export function planIn(text: string): Saved {
  const x = parse(text);
  const s = x?.kyn_backup === 1 ? x.planner_state?.[0] : null;
  const f = s?.family as Family | undefined;
  if (!f || !Array.isArray(f.members) || !f.members.length || !Array.isArray(f.assets) || !f.assumptions) throw new Error('이 파일에는 되돌릴 계획이 없어요.');
  const ids = [...f.members, ...(f.corporations ?? [])].map((m) => m.id);
  if (ids.some((i) => typeof i !== 'string') || f.assets.some((a) => !Array.isArray(a.holdings) || a.holdings.some((h) => !ids.includes(h.owner_id)))) throw new Error('파일이 망가졌어요. 소유자를 찾을 수 없는 자산이 있어요.');
  return { family: f, selection: (s.selection as Selection | null) ?? null };
}
