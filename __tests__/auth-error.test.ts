import { createClient } from '@supabase/supabase-js';
import { expect, it } from 'vitest';
import { loginError } from '@/lib/authError';

const login = async (fetch: typeof globalThis.fetch) => loginError((await createClient('http://localhost:54321', 'x', { global: { fetch }, auth: { persistSession: false } }).auth.signInWithPassword({ email: 'a@example.com', password: 'x' })).error);
const reply = (status: number, body: object) => login(async () => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } }));

it('실제 로그인 라이브러리가 내는 오류를 원인대로 말한다', async () => {
  expect(await login(async () => { throw new TypeError('Failed to fetch'); })).toMatch(/인터넷에 연결되지/);
  expect(await reply(400, { code: 400, error_code: 'invalid_credentials', msg: 'x' })).toMatch(/올바르지 않아요/);
  expect(await reply(400, { code: 400, error_code: 'email_not_confirmed', msg: 'x' })).toMatch(/이메일 확인/);
  expect(await reply(429, { code: 429, error_code: 'over_request_rate_limit', msg: 'x' })).toMatch(/너무 여러 번/);
  for (const n of [500, 503, 522]) expect(await reply(n, { msg: 'x' })).toMatch(/서버가 응답하지/);
});
