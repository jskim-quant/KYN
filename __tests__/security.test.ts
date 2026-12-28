import { NextRequest } from 'next/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { isLocked, lock, planIn, unlock } from '@/lib/planner/backup';
import { expired, forget, idleMinutes, setIdleMinutes, touch } from '@/lib/planner/session';

vi.mock('next/headers', () => ({ cookies: async () => ({ getAll: () => [] }) }));

const plan = { kyn_backup: 1, planner_state: [{ family: { name: 't', members: [{ id: 'A', name: '합성' }], corporations: [], assets: [{ id: 'L', holdings: [{ owner_id: 'A' }] }], assumptions: {} }, selection: null }] };

describe('백업 파일', () => {
  it('암호를 건 파일은 내용이 보이지 않고, 맞는 암호로만 열린다', async () => {
    const text = JSON.stringify({ ...plan, memo: '비밀토지 10억' }), a = await lock(text, '긴암호문장열두글자'), b = await lock(text, '긴암호문장열두글자');
    expect(a).not.toContain('비밀'); expect(a).not.toBe(b); expect(isLocked(a)).toBe(true); expect(isLocked(text)).toBe(false);
    expect(await unlock(a, '긴암호문장열두글자')).toBe(text);
    await expect(unlock(a, '틀린암호')).rejects.toThrow(/암호가 다르거나/);
    const x = JSON.parse(a); x.data = `${x.data.slice(0, 10)}${x.data[10] === 'A' ? 'B' : 'A'}${x.data.slice(11)}`;
    await expect(unlock(JSON.stringify(x), '긴암호문장열두글자')).rejects.toThrow(/망가졌어요/); // 한 글자만 바뀌어도 거절
  });
  it('되돌릴 수 없는 파일은 이유를 말하고 거절한다', () => {
    expect(planIn(JSON.stringify(plan)).family!.members).toHaveLength(1);
    expect(() => planIn('사진')).toThrow(/KYN에서/); expect(() => planIn('{}')).toThrow(/계획이 없어요/);
    const bad = structuredClone(plan); bad.planner_state[0].family.assets[0].holdings[0].owner_id = 'Z';
    expect(() => planIn(JSON.stringify(bad))).toThrow(/소유자/);
  });
});

describe('자동 로그아웃', () => {
  const box = () => { const m = new Map<string, string>(); return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, removeItem: (k: string) => { m.delete(k); } }; };
  it('정한 시간을 넘긴 뒤에만 끝난다', () => {
    const s = box(), M = 60_000;
    expect(expired(1e9, s)).toBe(false); touch(1e9, s);
    expect(expired(1e9 + 30 * M, s)).toBe(false); expect(expired(1e9 + 30 * M + 1, s)).toBe(true);
    setIdleMinutes(1440, s); expect(expired(1e9 + 31 * M, s)).toBe(false);
    s.setItem('kyn_idle_minutes', '99999999'); expect(idleMinutes(s)).toBe(30); // 목록에 없는 값은 쓰지 않는다
    forget(s); expect(expired(9e12, s)).toBe(false);
  });
});

describe('계산 서버로 가는 문', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });
  const call = async (method: 'GET' | 'POST', path: string, body?: unknown, headers: Record<string, string> = {}) => {
    const mod = await import('@/app/api/succession/[...path]/route');
    const req = new NextRequest(`http://localhost/api/succession/${path}`, { method, headers, body: body === undefined ? undefined : typeof body === 'string' ? body : JSON.stringify(body) });
    return mod[method](req, { params: Promise.resolve({ path: path.split('/') }) });
  };
  it('다른 사이트, 큰 입력, 모르는 주소, 합성이 아닌 데모 자료를 막는다', async () => {
    const up = vi.fn(async (_u: string, _o: RequestInit) => new Response('{}', { status: 200, headers: { 'content-type': 'application/json', 'retry-after': '7' } }));
    vi.stubGlobal('fetch', up);
    expect((await call('GET', 'info', undefined, { 'sec-fetch-site': 'cross-site' })).status).toBe(403);
    expect((await call('GET', 'secrets')).status).toBe(404);
    expect((await call('POST', 'snapshot', 'x'.repeat(200_001))).status).toBe(413);
    for (const p of ['snapshot', 'balance-sheet']) expect((await call('POST', p, { synthetic: false })).status).toBe(401);
    expect(up).not.toHaveBeenCalled();
    const ok = await call('POST', 'snapshot', { synthetic: true }, { 'x-forwarded-for': '203.0.113.9' });
    expect(ok.status).toBe(200); expect(ok.headers.get('retry-after')).toBe('7'); expect(ok.headers.get('cache-control')).toBe('no-store');
    expect(JSON.stringify(up.mock.calls[0][1])).not.toContain('203.0.113.9');
  });
  it('배포 환경에서는 로그인하지 않으면 쓸 수 없다', async () => {
    vi.stubEnv('NODE_ENV', 'production'); vi.stubEnv('KYN_PUBLIC_DEMO', '');
    expect((await call('GET', 'info')).status).toBe(401);
    expect((await call('GET', 'info', undefined, { authorization: 'Bearer nope' })).status).toBe(401);
  });
});
