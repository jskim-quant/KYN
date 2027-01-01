import { createServerClient } from '@supabase/ssr';
import { cookies } from 'next/headers';
import { createHash } from 'crypto';
import { NextRequest, NextResponse } from 'next/server';

export const dynamic = 'force-dynamic';

const BACKEND = process.env.KYN_BACKEND_URL ?? 'http://localhost:8000';
const ALLOWED = [
  /^GET (info|rules|demo|law-status|market-data|regions)$/,
  /^POST (law-check|ask|analyze|precision|calibrate|region|snapshot|stopping|corporate|balance-sheet)$/,
  /^(GET|DELETE) jobs\/[\w-]{20,64}$/,
  /^GET jobs\/[\w-]{20,64}\/report\.pdf$/,
];
const MAX_BODY = 200_000, MAX_DATA = 2_000_000;

/** 로그인한 사용자 id. 개발 환경이나 공개 데모에서는 'demo'. */
async function whoAmI(req: NextRequest): Promise<string | null> {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  // 휴대폰 앱은 쿠키 대신 로그인 열쇠를 보낸다. 열쇠가 틀리면 데모로 넘어가지 않는다
  const bearer = req.headers.get('authorization')?.match(/^Bearer (.+)$/)?.[1];
  if (bearer) {
    if (!url || !key) return null;
    const { data } = await createServerClient(url, key, { cookies: { getAll: () => [] } }).auth.getUser(bearer);
    return data.user?.id ?? null;
  }
  if (url && key) {
    const jar = await cookies();
    const supabase = createServerClient(url, key, { cookies: { getAll: () => jar.getAll() } });
    const { data } = await supabase.auth.getUser();
    if (data.user) return data.user.id;
  }
  const open = process.env.NODE_ENV !== 'production' || process.env.KYN_PUBLIC_DEMO === '1';
  return open ? 'demo' : null;
}

async function forward(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const path = (await params).path.join('/');
  if (!ALLOWED.some((r) => r.test(`${req.method} ${path}`))) {
    return NextResponse.json({ detail: '지원하지 않는 요청이에요' }, { status: 404 });
  }
  // 다른 사이트가 로그인한 사람의 브라우저를 빌려 부르지 못하게 한다
  if (req.headers.get('sec-fetch-site') === 'cross-site') return NextResponse.json({ detail: '다른 사이트에서는 쓸 수 없어요' }, { status: 403 });
  const user = await whoAmI(req).catch(() => null);
  if (!user) return NextResponse.json({ detail: '로그인이 필요해요' }, { status: 401 });

  const body = req.method === 'POST' ? await read(req, path === 'calibrate' ? MAX_DATA : MAX_BODY) : undefined;
  if (body === null) return NextResponse.json({ detail: '입력이 너무 커요' }, { status: 413 });
  if (user === 'demo' && ['analyze', 'precision', 'snapshot', 'balance-sheet'].includes(path)) {
    const parsed = safeParse(body);
    if ((['snapshot', 'balance-sheet'].includes(path) ? parsed : parsed?.family)?.synthetic !== true) {
      return NextResponse.json({ detail: '로그인하지 않으면 합성 데이터만 분석할 수 있어요' }, { status: 401 });
    }
  }

  // 접속 주소는 그대로 넘기지 않고 구분만 되게 바꾼다. 횟수를 셀 때만 쓰고 저장하지 않는다
  const ip = req.headers.get('x-forwarded-for')?.split(',').pop()?.trim() ?? '';
  const headers: Record<string, string> = { 'x-kyn-user': user, 'x-kyn-client': createHash('sha256').update(ip).digest('hex').slice(0, 16) };
  if (body) headers['content-type'] = 'application/json';
  if (process.env.KYN_API_TOKEN) headers.authorization = `Bearer ${process.env.KYN_API_TOKEN}`;
  try {
    const res = await fetch(`${BACKEND}/v3/${path}${req.nextUrl.search}`, { method: req.method, headers, body, cache: 'no-store' });
    // 이 주소에 KYN이 아닌 프로그램이 떠 있으면 없는 경로(404)나 못 쓰는 방식(405)이라고 답한다
    if (res.status === 405 || (res.status === 404 && !path.startsWith('jobs/'))) {
      return NextResponse.json({ detail: '계산 서버 자리에 다른 프로그램이나 예전 KYN 서버가 켜져 있어요. 모두 끄고 npm run phone으로 다시 켜 주세요' }, { status: 503 });
    }
    const out = new NextResponse<unknown>(res.status === 204 ? null : await res.arrayBuffer(), { status: res.status });
    for (const h of ['content-type', 'content-disposition', 'retry-after']) {
      const v = res.headers.get(h);
      if (v) out.headers.set(h, v);
    }
    out.headers.set('cache-control', 'no-store');
    return out;
  } catch {
    return NextResponse.json({ detail: '계산 서버에 연결하지 못했어요' }, { status: 503 });
  }
}

/** 정한 크기를 넘으면 다 받지 않고 끊는다. */
async function read(req: NextRequest, max: number): Promise<string | null> {
  if (Number(req.headers.get('content-length') ?? 0) > max) return null;
  const parts: Uint8Array[] = [];
  let n = 0;
  const r = req.body?.getReader();
  for (let x = await r?.read(); x && !x.done; x = await r?.read()) {
    n += x.value.length;
    if (n > max) { await r?.cancel(); return null; }
    parts.push(x.value);
  }
  return Buffer.concat(parts).toString('utf8');
}

function safeParse(text?: string): { synthetic?: boolean; family?: { synthetic?: boolean } } | null {
  try {
    return JSON.parse(text ?? '');
  } catch {
    return null;
  }
}

export { forward as GET, forward as POST, forward as DELETE };
