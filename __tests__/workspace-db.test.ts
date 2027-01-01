import { PGlite } from '@electric-sql/pglite';
import { readFileSync } from 'fs';
import { beforeAll, describe, expect, it } from 'vitest';
import { blocked, type Event, type Kind, type Role } from '@/lib/planner/workspace';

/** 실제 Postgres에 마이그레이션을 그대로 올리고, 로그인한 사람으로 바꿔 가며 권한을 시험한다. */
const db = new PGlite();
const id = (n: number) => `00000000-0000-0000-0000-${String(n).padStart(12, '0')}`;
const [OWNER, MEMBER, PRO, REVIEW, VIEW, STRANGER] = [1, 2, 3, 4, 5, 6].map(id);
let fam = '';
const sql = (f: string) => readFileSync(`supabase/${f}`, 'utf8');
async function as<T>(who: string | null, text: string, args: unknown[] = []): Promise<T[]> {
  return db.transaction(async (tx) => {
    await tx.exec(`set local role ${who ? 'authenticated' : 'anon'}; set local request.uid = '${who ?? ''}';`);
    return (await tx.query<T>(text, args)).rows;
  });
}
const one = async <T,>(who: string | null, text: string, args: unknown[] = []) => Object.values((await as<Record<string, T>>(who, text, args))[0])[0];
const no = (who: string | null, text: string, args: unknown[] = [], msg?: RegExp) => expect(as(who, text, args)).rejects.toThrow(msg);
const checklist = [{ key: 'value', label: '평가' }, { key: 'loan', label: '대출' }];

beforeAll(async () => {
  await db.exec(`create role anon nologin; create role authenticated nologin; create schema auth;
    create table auth.users (id uuid primary key, raw_user_meta_data jsonb default '{}');
    create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.uid', true), '')::uuid $$;
    grant usage on schema auth, public to anon, authenticated; grant execute on function auth.uid() to anon, authenticated;
    alter default privileges in schema public grant all on tables to anon, authenticated;`);
  // 확장과 함수 이름만 이 환경에 맞춘다. 나머지는 파일 그대로다
  await db.exec(sql('schema.sql').replace(/create extension.*;/, () => 'create function uuid_generate_v4() returns uuid language sql as $$ select gen_random_uuid() $$;'));
  await db.exec(sql('migrations/002_security_advisor_fixes.sql'));
  await db.exec(sql('migrations/003_planner_state.sql'));
  await db.exec(sql('migrations/004_workspace.sql'));
  await db.exec(sql('migrations/004_workspace.sql')); // 두 번 실행해도 된다
  for (const [u, n] of [[OWNER, '관리자'], [MEMBER, '가족'], [PRO, '세무'], [REVIEW, '검토'], [VIEW, '보기'], [STRANGER, '남']]) await db.query('insert into auth.users values ($1, $2)', [u, JSON.stringify({ name: n })]);
  const made = await one<{ family_id: string; invite_code: string }>(OWNER, `select create_family('합성 가족')`);
  fam = made.family_id;
  await as(MEMBER, 'select join_family($1)', [made.invite_code]);
}, 60_000);

const join = async (who: string, role: string, name: string) => { const code = await one<string>(OWNER, 'select invite_member($1, $2)', [fam, role]); await as(who, 'select accept_invite($1, $2)', [code, name]); return code; };
const save = (who: string, list: unknown = checklist) => one<string>(who, 'select save_version($1, $2, $3)', [fam, '첫 계획', JSON.stringify({ family: { secret: '재산' }, plan: 'P1', checklist: list })]);
const act = (who: string, v: string, kind: string, item: string | null = null, body = '') => as(who, 'select add_review($1, $2, $3, $4)', [v, kind, item, body]);

describe('사람과 권한', () => {
  it('초대는 한 번만 쓰고, 관리자만 만든다', async () => {
    const code = await join(PRO, 'tax_professional', '김세무');
    await no(STRANGER, 'select accept_invite($1, $2)', [code, '남'], /쓸 수 없는/);
    await no(MEMBER, 'select invite_member($1, $2)', [fam, 'reviewer'], /관리자만/);
    await no(OWNER, 'select invite_member($1, $2)', [fam, 'owner']);
    await join(REVIEW, 'reviewer', '이검토'); await join(VIEW, 'viewer', '박보기');
    const people = await as<{ name: string; role: string }>(VIEW, 'select * from list_people($1)', [fam]);
    expect(people.map((p) => p.role).sort()).toEqual(['editor', 'owner', 'reviewer', 'tax_professional', 'viewer']);
    expect(await as(STRANGER, 'select * from list_people($1)', [fam])).toEqual([]);
  });
  it('자기 프로필의 가족과 역할을 직접 바꿀 수 없다', async () => {
    await no(STRANGER, 'update profiles set family_id = $1 where id = $2', [fam, STRANGER], /permission denied/);
    await no(MEMBER, `update profiles set role = 'owner' where id = $1`, [MEMBER], /permission denied/);
    await as(MEMBER, `update profiles set name = '새 이름' where id = $1`, [MEMBER]);
    await no(PRO, `insert into workspace_members (family_id, user_id, role) values ($1, $2, 'owner')`, [fam, PRO], /permission denied/);
  });
  it('보기 전용이 된 가족은 기존 표에도 쓰지 못한다', async () => {
    const add = `insert into planner_state (family_id, family) values ($1, '{}') on conflict (family_id) do update set family = excluded.family`;
    await as(MEMBER, add, [fam]);
    await as(OWNER, 'select set_member_role($1, $2, $3)', [fam, MEMBER, 'viewer']);
    await no(MEMBER, add, [fam], /row-level security/);
    expect((await as(MEMBER, 'select * from planner_state')).length).toBe(1);
    await as(OWNER, 'select set_member_role($1, $2, $3)', [fam, MEMBER, 'editor']);
    await as(MEMBER, add, [fam]);
  });
});

describe('검토와 승인', () => {
  it('요청, 점검, 승인 순서를 데이터베이스가 지킨다', async () => {
    const v = await save(MEMBER);
    await no(PRO, 'select add_review($1, $2)', [v, 'approve'], /요청한 버전만/);
    await act(MEMBER, v, 'request');
    for (const who of [OWNER, MEMBER, VIEW]) await expect(act(who, v, 'approve')).rejects.toThrow(/전문가나 검토자만/);
    await expect(act(STRANGER, v, 'comment', null, '안녕')).rejects.toThrow(/권한이 없어요/);
    await expect(act(VIEW, v, 'comment', null, '안녕')).rejects.toThrow(/보기 권한/);
    await expect(act(PRO, v, 'approve')).rejects.toThrow(/2개/);
    await act(PRO, v, 'check_ok', 'value');
    await expect(act(PRO, v, 'check_ok', 'made-up')).rejects.toThrow(/없는 항목/);
    await expect(act(PRO, v, 'check_issue', 'loan')).rejects.toThrow(/이유/);
    await act(PRO, v, 'check_issue', 'loan', '은행 확인서가 없어요');
    await expect(act(PRO, v, 'approve')).rejects.toThrow(/1개/);
    await act(REVIEW, v, 'check_ok', 'loan');
    await act(PRO, v, 'approve', null, '확인했어요');
    expect(await one(OWNER, 'select kind from review_events where version_id = $1 order by id desc limit 1', [v])).toBe('approve');
    await expect(act(PRO, v, 'reject', null, '번복')).rejects.toThrow(/요청한 버전만/);
  });
  it('자기가 만든 버전과 점검표 없는 버전은 승인할 수 없다', async () => {
    const mine = await save(PRO); await act(PRO, mine, 'request');
    await expect(act(PRO, mine, 'check_ok', 'value')).rejects.toThrow(/스스로/);
    const bare = await save(OWNER, null); await act(OWNER, bare, 'request');
    await expect(act(REVIEW, bare, 'approve')).rejects.toThrow(/점검표가 없는/);
    await act(REVIEW, bare, 'reject', null, '다시 만들어 주세요');
    await no(REVIEW, 'select save_version($1, $2, $3)', [fam, 'x', '{}'], /권한이 없어요/);
  });
  it('버전과 기록은 고치거나 지울 수 없다', async () => {
    for (const who of [OWNER, PRO]) {
      await no(who, `update plan_versions set title = 'x'`, [], /permission denied/); await no(who, 'delete from review_events', [], /permission denied/);
      await no(who, `insert into review_events (version_id, family_id, kind, author, author_name, author_role) select id, family_id, 'approve', $1, 'x', 'reviewer' from plan_versions limit 1`, [who], /permission denied/);
    }
    await expect(db.exec(`update plan_versions set title = 'x'`)).rejects.toThrow(/고칠 수 없어요/); // 서버 권한으로도
    expect((await as(STRANGER, 'select * from plan_versions')).length).toBe(0);
  });
  it('번호는 차례로 붙고 이력은 관리자만 본다', async () => {
    expect((await as<{ no: number }>(OWNER, 'select no from plan_versions order by no')).map((x) => x.no)).toEqual([1, 2, 3]);
    const log = await as<{ action: string; target: string }>(OWNER, 'select action, target from audit_log');
    expect(log.map((x) => x.action)).toEqual(expect.arrayContaining(['review_events:insert:approve', 'workspace_members:insert', 'planner_state:insert', 'planner_state:update']));
    expect(JSON.stringify(log)).not.toContain('재산');
    expect((await as(PRO, 'select * from audit_log')).length).toBe(0);
  });
});

describe('읽기 전용 공유', () => {
  it('주소를 아는 사람만 보고, 가족 입력은 빠지고, 취소하면 막힌다', async () => {
    const v = await one<string>(OWNER, 'select id from plan_versions where no = 1');
    await no(PRO, 'select share_version($1)', [v], /관리자만/);
    const token = await one<string>(OWNER, 'select share_version($1, 7)', [v]);
    const got = await one<{ state: string; payload: object; decision: { author_name: string } }>(null, 'select open_share($1)', [token]);
    expect(got.state).toBe('approved'); expect(got.decision.author_name).toBe('김세무'); expect(JSON.stringify(got)).not.toContain('재산');
    expect(await one(null, 'select open_share($1)', ['x'.repeat(64)])).toBeNull();
    await no(null, 'select * from plan_versions', [], /permission denied/); await no(OWNER, 'select token_hash from share_links', [], /permission denied/);
    const sid = await one<string>(OWNER, 'select id from share_links');
    await as(OWNER, 'select revoke_share($1)', [sid]);
    expect(await one(null, 'select open_share($1)', [token])).toBeNull();
  });
  it('전문가는 맡은 가족만 목록에서 본다', async () => {
    const list = await as<{ name: string; role: string }>(PRO, 'select * from my_workspaces()');
    expect(list.map((x) => [x.name, x.role])).toEqual([['합성 가족', 'tax_professional']]);
    expect(await as(STRANGER, 'select * from my_workspaces()')).toEqual([]);
    await as(OWNER, 'select set_member_role($1, $2, null)', [fam, PRO]);
    expect((await as(PRO, 'select * from plan_versions')).length).toBe(0);
  });
});

describe('화면의 규칙과 데이터베이스의 규칙', () => {
  it('무작위로 눌러도 둘이 항상 같은 판단을 한다', async () => {
    await join(PRO, 'tax_professional', '김세무');
    let seed = 7; const rnd = (n: number) => { seed = (seed * 48271) % 2147483647; return seed % n; };
    const roles: Record<string, Role | null> = { [OWNER]: 'owner', [MEMBER]: 'editor', [PRO]: 'tax_professional', [REVIEW]: 'reviewer', [VIEW]: 'viewer', [STRANGER]: null };
    const kinds: Kind[] = ['comment', 'request', 'withdraw', 'check_ok', 'check_ok', 'check_issue', 'approve', 'reject'], who = Object.keys(roles);
    let yes = 0, approved = 0;
    for (let g = 0; g < 30; g++) {
      const by = [OWNER, MEMBER, PRO][rnd(3)], v = await save(by), version = { created_by: by, payload: { checklist } as never };
      // 절반은 점검까지 마친 상태에서 시작해 승인 뒤의 규칙도 밟게 한다
      const head: [string, Kind, string | null][] = g % 2 ? [[OWNER, 'request', null], [REVIEW, 'check_ok', 'value'], [REVIEW, 'check_ok', 'loan']] : [];
      for (let i = 0; i < 24; i++) {
        const [u, k, item] = head[i] ?? ((q: Kind) => [who[rnd(6)], q, q.startsWith('check') ? ['value', 'loan', 'none'][rnd(9) % 3] : null] as const)(kinds[rnd(8)]), body = rnd(3) ? '이유' : ' ';
        const events = (await db.query<Event>('select * from review_events where version_id = $1 order by id', [v])).rows;
        const mine = blocked(version, events, { id: u, role: roles[u] }, k, item, body);
        const real = await act(u, v, k, item, body).then(() => null, (e: Error) => e.message);
        expect([k, u, real]).toEqual([k, u, mine]);
        if (real === null) { yes++; if (k === 'approve') approved++; }
      }
    }
    expect(yes).toBeGreaterThan(60); expect(approved).toBeGreaterThan(0);
  }, 60_000);
});
