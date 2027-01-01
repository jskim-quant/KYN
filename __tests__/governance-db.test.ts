import { PGlite } from '@electric-sql/pglite';
import { readFileSync } from 'fs';
import { beforeAll, describe, expect, it } from 'vitest';

/** 005까지 올린 실제 Postgres에서, 서로 다른 두 가족과 권한별 사람으로 시험한다. 모두 합성 자료다. */
const db = new PGlite();
const id = (n: number) => `00000000-0000-0000-0000-${String(n).padStart(12, '0')}`;
const [A, A2, VIEW, B, NEW, PRO] = [1, 2, 3, 4, 5, 6].map(id);
const sql = (f: string) => readFileSync(`supabase/${f}`, 'utf8');
let fa = '', fb = '';
async function as<T = Record<string, unknown>>(who: string | null, text: string, args: unknown[] = []): Promise<T[]> {
  return db.transaction(async (tx) => {
    await tx.exec(`set local role ${who ? 'authenticated' : 'anon'}; set local request.uid = '${who ?? ''}';`);
    return (await tx.query<T>(text, args)).rows;
  });
}
const one = async <T,>(who: string | null, text: string, args: unknown[] = []) => Object.values((await as<Record<string, T>>(who, text, args))[0])[0];
const no = (who: string | null, text: string, args: unknown[] = [], msg?: RegExp) => expect(as(who, text, args)).rejects.toThrow(msg);
const count = async (t: string, f: string) => Number(Object.values((await db.query<Record<string, unknown>>(`select count(*) from ${t} where family_id = $1`, [f])).rows[0])[0]);
const OWN = ['family_members', 'assets', 'past_gifts', 'transfer_plans', 'corporations', 'debts', 'macro_settings', 'planner_state', 'plan_versions', 'review_events', 'workspace_members', 'workspace_invites', 'share_links', 'audit_log'];

async function fill(owner: string, f: string, n: number) {
  const m = id(n), a = id(n + 1), c = id(n + 2);
  await as(owner, `insert into family_members (id, family_id, name, relation) values ($1, $2, '합성', '본인')`, [m, f]);
  await as(owner, `insert into assets (id, family_id, owner_member_id, name, asset_type, current_value) values ($1, $2, $3, '비밀토지', '토지', 10)`, [a, f, m]);
  await as(owner, `insert into asset_shares (asset_id, member_id, pct) values ($1, $2, 100)`, [a, m]);
  await as(owner, `insert into corporations (id, family_id, name) values ($1, $2, '합성법인')`, [c, f]);
  await as(owner, `insert into planner_state (family_id, family) values ($1, '{"secret":"비밀계획"}')`, [f]);
  const v = await one<string>(owner, `select save_version($1, '계획', '{"checklist":[]}')`, [f]);
  await as(owner, `select add_review($1, 'comment', null, '의견')`, [v]); await as(owner, `select share_version($1, 7)`, [v]);
  return { m, a, c };
}

beforeAll(async () => {
  await db.exec(`create role anon nologin; create role authenticated nologin; create schema auth;
    create table auth.users (id uuid primary key, raw_user_meta_data jsonb default '{}');
    create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.uid', true), '')::uuid $$;
    grant usage on schema auth, public to anon, authenticated; grant execute on function auth.uid() to anon, authenticated;
    alter default privileges in schema public grant all on tables to anon, authenticated;`);
  await db.exec(sql('schema.sql').replace(/create extension.*;/, () => 'create function uuid_generate_v4() returns uuid language sql as $$ select gen_random_uuid() $$;'));
  for (const u of [A, A2, VIEW, B, NEW, PRO]) await db.query('insert into auth.users values ($1)', [u]);
  await db.exec(sql('migrations/002_security_advisor_fixes.sql')); await db.exec(sql('migrations/003_planner_state.sql')); await db.exec(sql('migrations/004_workspace.sql'));
  const old = await one<{ family_id: string; invite_code: string }>(A, `select create_family('가 가족')`);
  fa = old.family_id; await as(A2, 'select join_family($1)', [old.invite_code]);
  await db.exec(sql('migrations/005_data_governance.sql')); await db.exec(sql('migrations/005_data_governance.sql'));
  expect(old.invite_code).toHaveLength(6);
  expect((await one<{ error?: string }>(NEW, 'select join_family($1)', [old.invite_code])).error).toMatch(/쓸 수 없는/); // 예전 코드는 막힌다
  fb = (await one<{ family_id: string }>(B, `select create_family('나 가족')`)).family_id;
  await as(VIEW, 'select accept_invite($1, $2)', [await one(A, `select invite_member($1, 'viewer')`, [fa]), '보기']);
  await as(PRO, 'select accept_invite($1, $2)', [await one(A, `select invite_member($1, 'tax_professional')`, [fa]), '세무']);
}, 60_000);

describe('초대 코드', () => {
  it('관리자만 만들고, 7일 뒤에는 못 쓰고, 다시 만들면 앞의 코드가 막힌다', async () => {
    await no(A2, 'select new_family_code($1)', [fa], /관리자만/); await no(B, 'select new_family_code($1)', [fa], /관리자만/);
    const first = await one<string>(A, 'select new_family_code($1)', [fa]), code = await one<string>(A, 'select new_family_code($1)', [fa]);
    expect(code).toMatch(/^[0-9A-F]{32}$/); expect(code).not.toBe(first);
    expect((await one<{ error?: string }>(NEW, 'select join_family($1)', [first])).error).toBeTruthy();
    await db.query(`update families set invite_expires_at = now() - interval '1 second' where id = $1`, [fa]);
    expect((await one<{ error?: string }>(NEW, 'select join_family($1)', [code])).error).toBeTruthy();
    await no(A2, 'select invite_code from families', [], /permission denied/);
  });
  it('한 시간에 열 번 틀리면 맞는 코드도 받지 않는다', async () => {
    for (let i = 0; i < 12; i++) await as(NEW, 'select join_family($1)', [`X${i}`]);
    const code = await one<string>(A, 'select new_family_code($1)', [fa]);
    expect((await one<{ error?: string }>(NEW, 'select join_family($1)', [code])).error).toMatch(/너무 많이/);
    await db.exec(`update join_attempts set at = at - interval '61 minutes'`);
    expect(await one(NEW, 'select join_family($1)', [code])).toEqual({ family_id: fa });
    await no(NEW, 'select create_family($1)', ['몰래'], /이미 연결된/);
    await as(NEW, 'select leave_family($1)', [fa]);
  });
});

describe('가족 사이의 벽', () => {
  it('다른 가족의 자료는 어떤 표에서도 보이지 않고 바꿀 수 없다', async () => {
    const x = await fill(A, fa, 100); await fill(B, fb, 200);
    for (const t of [...OWN, 'families', 'asset_shares', 'corp_shares']) {
      const seen = JSON.stringify(await as(B, `select ${{ families: 'id, name', workspace_invites: 'id, family_id', share_links: 'id, family_id' }[t] ?? '*'} from ${t}`));
      expect(seen, t).not.toContain(fa); expect(seen, t).not.toContain(x.a);
      await no(null, `select 1 from ${t}`, [], /permission denied/);
    }
    for (const q of [`update assets set current_value = 0 where id = '${x.a}'`, `delete from assets where id = '${x.a}'`, `delete from asset_shares where asset_id = '${x.a}'`, `update planner_state set family = null where family_id = '${fa}'`, `update families set name = '훔침' where id = '${fa}'`]) {
      expect(await as(B, `${q} returning 1`).catch(() => []), q).toEqual([]);
    }
    await no(B, `insert into assets (family_id, name, asset_type, current_value) values ($1, 'x', '토지', 1)`, [fa], /row-level security/);
    await no(B, 'select export_family($1)', [fa], /권한이 없어요/); await no(B, 'select delete_family($1, $2)', [fa, '가 가족'], /관리자만/);
    expect((await db.query<{ current_value: string }>('select current_value from assets where id = $1', [x.a])).rows[0].current_value).toBe('10.00');
  });
  it('구성원은 가족을 통째로 지우지 못하고, 보기 전용은 지분도 고치지 못한다', async () => {
    await no(A2, 'delete from families where id = $1', [fa], /permission denied/);
    await as(A, `select set_member_role($1, $2, 'viewer')`, [fa, A2]);
    expect(await as(A2, `update families set name = 'x' returning id`).catch(() => [])).toEqual([]);
    expect(await as(A2, 'delete from asset_shares returning asset_id')).toEqual([]);
    await no(A2, `insert into corp_shares (corp_id, member_id, pct) values ($1, $2, 50)`, [id(102), id(100)], /row-level security/);
    await as(A, `select set_member_role($1, $2, 'editor')`, [fa, A2]);
    expect((await as(A2, 'update asset_shares set pct = 100 returning asset_id')).length).toBe(1);
  });
});

describe('내려받기와 삭제', () => {
  it('자료를 빠짐없이 담고, 비밀 값은 빼고, 이력을 남긴다', async () => {
    const x = await one<Record<string, unknown[]>>(A, 'select export_family($1)', [fa]), text = JSON.stringify(x);
    for (const t of ['family_members', 'assets', 'asset_shares', 'corporations', 'planner_state', 'plan_versions', 'review_events', 'people', 'audit_log']) expect(x[t].length, t).toBeGreaterThan(0);
    expect(text).toContain('비밀계획'); expect(text).not.toContain(fb); expect(text).not.toMatch(/hash_text|code_hash|token_hash|invite_code/);
    expect((await one<Record<string, unknown>>(A2, 'select export_family($1)', [fa])).audit_log).toBeUndefined();
    for (const who of [VIEW, PRO]) await no(who, 'select export_family($1)', [fa], /권한이 없어요/);
    expect((await as<{ action: string }>(A, 'select action from audit_log')).filter((l) => l.action === 'families:export').length).toBe(2);
  });
  it('계정을 지우면 이력의 사람 표시도 지워진다', async () => {
    await no(A, 'select delete_account()', [], /먼저 지워/);
    await as(PRO, 'select delete_account()');
    expect((await db.query('select 1 from auth.users where id = $1 union all select 1 from profiles where id = $1', [PRO])).rows).toEqual([]);
    expect((await db.query('select 1 from audit_log where actor = $1 or target = $1::text', [PRO])).rows).toEqual([]);
  });
  it('이름을 정확히 적은 관리자만 지우고, 그 가족 자료만 남김없이 사라진다', async () => {
    await no(A2, 'select delete_family($1, $2)', [fa, '가 가족'], /관리자만/); await no(A, 'select delete_family($1, $2)', [fa, '나 가족'], /이름이 달라요/);
    const before = Object.fromEntries(await Promise.all(OWN.map(async (t) => [t, await count(t, fb)])));
    await as(A, 'select delete_family($1, $2)', [fa, '가 가족']);
    for (const t of OWN) { expect(await count(t, fa), t).toBe(0); expect(await count(t, fb), t).toBe(before[t]); }
    expect((await db.query('select 1 from asset_shares where asset_id = $1', [id(101)])).rows).toEqual([]);
    expect((await db.query('select family_id, role from profiles where id = $1', [A])).rows).toEqual([{ family_id: null, role: 'member' }]);
    await as(A, 'select delete_account()');
  });
});

describe('빠진 표가 없는지', () => {
  it('모든 표에 행 단위 보안이 켜져 있고, 권한 높은 함수는 실행 경로를 고정했다', async () => {
    expect((await db.query(`select relname from pg_class where relnamespace = 'public'::regnamespace and relkind = 'r' and not relrowsecurity`)).rows).toEqual([]);
    expect((await db.query(`select proname from pg_proc where pronamespace = 'public'::regnamespace and prosecdef and not coalesce(array_to_string(proconfig, ','), '') like '%search_path=%'`)).rows).toEqual([]);
    const open = (await db.query<{ proname: string }>(`select proname from pg_proc where pronamespace = 'public'::regnamespace and prosecdef and has_function_privilege('anon', oid, 'execute')`)).rows;
    expect(open.map((x) => x.proname)).toEqual(['open_share']);
  });
});
