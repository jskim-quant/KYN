/** 자리를 비우면 로그아웃한다. 마지막으로 쓴 시각은 이 브라우저의 모든 KYN 탭이 함께 본다. */
export const IDLE = [[30, '30분'], [60 * 24, '하루'], [60 * 24 * 7, '일주일']] as const;
const SEEN = 'kyn_seen', LIMIT = 'kyn_idle_minutes';
type Box = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const box = (): Box | null => { try { return window.localStorage; } catch { return null; } };

export const idleMinutes = (s: Box | null = box()): number => { const n = Number(s?.getItem(LIMIT)); return IDLE.some(([m]) => m === n) ? n : IDLE[0][0]; };
export const setIdleMinutes = (n: number, s: Box | null = box()) => s?.setItem(LIMIT, String(n));
export const touch = (now = Date.now(), s: Box | null = box()) => s?.setItem(SEEN, String(now));
export const forget = (s: Box | null = box()) => s?.removeItem(SEEN);
export function expired(now = Date.now(), s: Box | null = box()): boolean {
  const seen = Number(s?.getItem(SEEN) ?? 0);
  return seen > 0 && now - seen > idleMinutes(s) * 60_000;
}
