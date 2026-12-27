-- 전문가 검토: 사람별 권한, 계획 버전, 검토 기록, 승인, 읽기 전용 공유, 변경 이력.
-- Supabase Dashboard > SQL Editor에서 003 다음에 한 번 실행한다. 다시 실행해도 된다. 기존 자료는 지우지 않는다.
--
-- 권한          보기  의견  고치기  버전 저장·검토 요청  점검·승인·반려  사람 관리
-- owner          O     O     O      O                    -              O
-- editor         O     O     O      O                    -              -
-- viewer         O     -     -      -                    -              -
-- tax_professional O   O     -      O                    O(남이 만든 버전만)  -
-- reviewer       O     O     -      -                    O              -
--
-- 화면이 아니라 여기서 권한을 판단한다. 승인은 이 사람들이 눌렀다는 기록일 뿐, 세무사 자격을 확인해 주지 않는다.

-- 1. 프로필의 가족과 역할은 함수로만 바꾼다. 그전에는 본인 프로필의 family_id와 role을 직접 고칠 수 있었다.
revoke insert, update, delete on profiles from authenticated, anon;
grant update (name, updated_at) on profiles to authenticated;

create table if not exists workspace_members (
  family_id    uuid references families(id) on delete cascade not null,
  user_id      uuid references auth.users(id) on delete cascade not null,
  role         text not null check (role in ('owner', 'editor', 'viewer', 'tax_professional', 'reviewer')),
  display_name text not null default '',
  created_at   timestamptz not null default now(),
  primary key (family_id, user_id)
);
create table if not exists workspace_invites (
  id          uuid primary key default gen_random_uuid(),
  family_id   uuid references families(id) on delete cascade not null,
  role        text not null check (role in ('editor', 'viewer', 'tax_professional', 'reviewer')),
  code_hash   text unique not null,
  created_by  uuid not null,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null default now() + interval '7 days',
  used_by     uuid, used_at timestamptz
);
create table if not exists plan_versions (
  id           uuid primary key default gen_random_uuid(),
  family_id    uuid references families(id) on delete cascade not null,
  no           integer not null,
  title        text not null,
  payload      jsonb not null,           -- 입력, 고른 방법, 결과 요약, 점검표, 엔진·규칙 버전
  content_hash text not null,
  created_by   uuid not null, author_name text not null, author_role text not null,
  created_at   timestamptz not null default now(),
  unique (family_id, no)
);
create table if not exists review_events (
  id          bigint generated always as identity primary key,
  version_id  uuid references plan_versions(id) on delete cascade not null,
  family_id   uuid references families(id) on delete cascade not null,
  kind        text not null check (kind in ('comment', 'request', 'withdraw', 'check_ok', 'check_issue', 'approve', 'reject')),
  item        text,                      -- 점검표 항목
  body        text not null default '' check (length(body) <= 4000),
  author      uuid not null, author_name text not null, author_role text not null,
  created_at  timestamptz not null default now()
);
create table if not exists share_links (
  id          uuid primary key default gen_random_uuid(),
  version_id  uuid references plan_versions(id) on delete cascade not null,
  family_id   uuid references families(id) on delete cascade not null,
  token_hash  text unique not null,
  created_by  uuid not null, created_at timestamptz not null default now(),
  expires_at  timestamptz not null, revoked_at timestamptz, opened integer not null default 0
);
create table if not exists audit_log (
  id bigint generated always as identity primary key,
  family_id uuid not null, actor uuid, action text not null, target text, created_at timestamptz not null default now()
);
create index if not exists review_events_version on review_events (version_id, id);
create index if not exists audit_log_family on audit_log (family_id, id desc);

-- 2. 누구인지와 역할
create or replace function workspace_role(fid uuid) returns text
language sql stable security definer set search_path = public as $$
  select coalesce(
    (select case when role in ('owner', 'admin') then 'owner' end from profiles where id = auth.uid() and family_id = fid),
    (select role from workspace_members where family_id = fid and user_id = auth.uid()),
    (select 'editor' from profiles where id = auth.uid() and family_id = fid))
$$;
create or replace function my_display_name(fid uuid) returns text
language sql stable security definer set search_path = public as $$
  select coalesce((select nullif(display_name, '') from workspace_members where family_id = fid and user_id = auth.uid()),
                  (select nullif(name, '') from profiles where id = auth.uid()), '이름 없음')
$$;
create or replace function hash_text(t text) returns text language sql immutable set search_path = public as $$
  select encode(sha256(convert_to(t, 'UTF8')), 'hex')
$$;

create or replace function version_state(vid uuid) returns text
language sql stable security definer set search_path = public as $$
  select coalesce((select case kind when 'request' then 'requested' when 'approve' then 'approved' when 'reject' then 'rejected' else 'draft' end
    from review_events where version_id = vid and kind in ('request', 'withdraw', 'approve', 'reject') order by id desc limit 1), 'draft')
$$;

-- 3. 읽기는 정책으로, 쓰기는 함수로만
alter table workspace_members enable row level security;
alter table workspace_invites enable row level security;
alter table plan_versions enable row level security;
alter table review_events enable row level security;
alter table share_links enable row level security;
alter table audit_log enable row level security;
do $$ declare t text; begin
  foreach t in array array['workspace_members', 'plan_versions', 'review_events'] loop
    execute format('drop policy if exists %I on %I', t || '_read', t);
    execute format('create policy %I on %I for select to authenticated using (workspace_role(family_id) is not null)', t || '_read', t);
  end loop;
  foreach t in array array['workspace_invites', 'share_links', 'audit_log'] loop
    execute format('drop policy if exists %I on %I', t || '_read', t);
    execute format('create policy %I on %I for select to authenticated using (workspace_role(family_id) = ''owner'')', t || '_read', t);
  end loop;
  foreach t in array array['workspace_members', 'workspace_invites', 'plan_versions', 'review_events', 'share_links', 'audit_log'] loop
    execute format('revoke all on %I from anon', t);
    execute format('revoke insert, update, delete, truncate on %I from authenticated', t);
    execute format('grant select on %I to authenticated', t);
  end loop;
end $$;
-- 초대 코드와 공유 주소의 해시도 내보내지 않는다
revoke select on workspace_invites, share_links from authenticated;
grant select (id, family_id, role, created_at, expires_at, used_at) on workspace_invites to authenticated;
grant select (id, version_id, family_id, created_at, expires_at, revoked_at, opened) on share_links to authenticated;

-- 보기 전용으로 바뀐 가족은 기존 표에도 쓰지 못한다
do $$ declare t text; begin
  foreach t in array array['family_members', 'assets', 'past_gifts', 'transfer_plans', 'corporations', 'debts', 'macro_settings', 'planner_state'] loop
    if to_regclass(t) is null then continue; end if;
    execute format('drop policy if exists %I on %I', t || '_can_insert', t);
    execute format('drop policy if exists %I on %I', t || '_can_update', t);
    execute format('drop policy if exists %I on %I', t || '_can_delete', t);
    execute format('create policy %I on %I as restrictive for insert to authenticated with check (workspace_role(family_id) in (''owner'', ''editor''))', t || '_can_insert', t);
    execute format('create policy %I on %I as restrictive for update to authenticated using (workspace_role(family_id) in (''owner'', ''editor''))', t || '_can_update', t);
    execute format('create policy %I on %I as restrictive for delete to authenticated using (workspace_role(family_id) in (''owner'', ''editor''))', t || '_can_delete', t);
  end loop;
end $$;

-- 4. 변경 이력. 누가 무엇을 했는지만 남기고 재산 내용은 적지 않는다
create or replace function write_audit() returns trigger
language plpgsql security definer set search_path = public as $$
declare r jsonb := to_jsonb(case when tg_op = 'DELETE' then old else new end); fid uuid := (r->>'family_id')::uuid;
begin
  if exists (select 1 from families where id = fid) then
    insert into audit_log (family_id, actor, action, target)
    values (fid, auth.uid(), tg_table_name || ':' || lower(tg_op) || coalesce(':' || (r->>'kind'), ''), coalesce(r->>'id', r->>'user_id', ''));
  end if;
  return null;
end $$;
do $$ declare t text; begin
  foreach t in array array['planner_state', 'workspace_members', 'workspace_invites', 'plan_versions', 'review_events', 'share_links', 'assets', 'family_members'] loop
    if to_regclass(t) is null then continue; end if;
    execute format('drop trigger if exists audit on %I', t);
    execute format('create trigger audit after insert or update or delete on %I for each row execute function write_audit()', t);
  end loop;
end $$;
create or replace function refuse_change() returns trigger language plpgsql set search_path = public as $$
begin raise exception '저장된 버전과 검토 기록은 고칠 수 없어요'; end $$;
drop trigger if exists frozen on plan_versions;
create trigger frozen before update on plan_versions for each row execute function refuse_change();
drop trigger if exists frozen on review_events;
create trigger frozen before update on review_events for each row execute function refuse_change();

-- 5. 사람
create or replace function invite_member(fid uuid, as_role text) returns text
language plpgsql security definer set search_path = public as $$
declare code text := replace(gen_random_uuid()::text, '-', '');
begin
  if workspace_role(fid) is distinct from 'owner' then raise exception '관리자만 초대할 수 있어요'; end if;
  insert into workspace_invites (family_id, role, code_hash, created_by) values (fid, as_role, hash_text(code), auth.uid());
  return code;
end $$;
create or replace function accept_invite(code text, my_name text) returns uuid
language plpgsql security definer set search_path = public as $$
declare v workspace_invites;
begin
  if auth.uid() is null then raise exception '로그인이 필요해요'; end if;
  if length(trim(my_name)) = 0 then raise exception '이름을 적어 주세요'; end if;
  select * into v from workspace_invites where code_hash = hash_text(trim(code)) for update;
  if v.id is null or v.used_at is not null or v.expires_at < now() then raise exception '쓸 수 없는 초대예요'; end if;
  if exists (select 1 from profiles where id = auth.uid() and family_id = v.family_id and role in ('owner', 'admin')) then raise exception '이미 관리자예요'; end if;
  insert into workspace_members (family_id, user_id, role, display_name) values (v.family_id, auth.uid(), v.role, left(trim(my_name), 60))
    on conflict (family_id, user_id) do update set role = excluded.role, display_name = excluded.display_name;
  update workspace_invites set used_by = auth.uid(), used_at = now() where id = v.id;
  return v.family_id;
end $$;
create or replace function set_member_role(fid uuid, member uuid, as_role text) returns void
language plpgsql security definer set search_path = public as $$
begin
  if workspace_role(fid) is distinct from 'owner' then raise exception '관리자만 바꿀 수 있어요'; end if;
  if as_role is null then
    delete from workspace_members where family_id = fid and user_id = member;
    update profiles set family_id = null, role = 'member' where id = member and family_id = fid and role not in ('owner', 'admin');
  elsif as_role = 'owner' then raise exception '관리자는 한 명이에요';
  else
    insert into workspace_members (family_id, user_id, role, display_name)
      select fid, id, as_role, coalesce(name, '') from profiles where id = member and (family_id = fid or exists (select 1 from workspace_members where family_id = fid and user_id = member))
      on conflict (family_id, user_id) do update set role = excluded.role;
  end if;
end $$;
create or replace function list_people(fid uuid) returns table (user_id uuid, name text, role text)
language sql stable security definer set search_path = public as $$
  select p.id, coalesce(nullif(m.display_name, ''), p.name, '이름 없음'), case when p.role in ('owner', 'admin') then 'owner' else coalesce(m.role, 'editor') end
    from profiles p left join workspace_members m on m.user_id = p.id and m.family_id = fid where p.family_id = fid and workspace_role(fid) is not null
  union
  select m.user_id, coalesce(nullif(m.display_name, ''), '이름 없음'), m.role from workspace_members m join profiles p on p.id = m.user_id
    where m.family_id = fid and p.family_id is distinct from fid and workspace_role(fid) is not null
$$;
create or replace function my_workspaces() returns table (family_id uuid, name text, role text, waiting bigint)
language sql stable security definer set search_path = public as $$
  select f.id, f.name, workspace_role(f.id), (select count(*) from plan_versions v where v.family_id = f.id and version_state(v.id) = 'requested')
    from families f where f.id in (select w.family_id from workspace_members w where w.user_id = auth.uid() union select p.family_id from profiles p where p.id = auth.uid())
$$;

-- 6. 버전과 검토
create or replace function save_version(fid uuid, v_title text, v_payload jsonb) returns uuid
language plpgsql security definer set search_path = public as $$
declare r text := workspace_role(fid); out_id uuid;
begin
  if r is null or r not in ('owner', 'editor', 'tax_professional') then raise exception '버전을 저장할 권한이 없어요'; end if;
  if length(v_payload::text) > 3000000 then raise exception '저장할 내용이 너무 커요'; end if;
  perform 1 from families where id = fid for update;  -- 번호가 겹치지 않게 차례로
  insert into plan_versions (family_id, no, title, payload, content_hash, created_by, author_name, author_role)
    values (fid, (select coalesce(max(no), 0) + 1 from plan_versions where family_id = fid), left(v_title, 200), v_payload, hash_text(v_payload::text), auth.uid(), my_display_name(fid), r) returning id into out_id;
  return out_id;
end $$;
create or replace function add_review(vid uuid, v_kind text, v_item text default null, v_body text default '') returns bigint
language plpgsql security definer set search_path = public as $$
declare v plan_versions; r text; st text; left_items integer; out_id bigint;
begin
  select * into v from plan_versions where id = vid for update;
  r := workspace_role(v.family_id);
  if v.id is null or r is null then raise exception '이 버전을 볼 권한이 없어요'; end if;
  st := version_state(vid);
  if v_kind = 'comment' then
    if r = 'viewer' then raise exception '보기 권한으로는 의견을 남길 수 없어요'; end if;
    if length(trim(v_body)) = 0 then raise exception '의견을 적어 주세요'; end if;
  elsif v_kind = 'request' then
    if r not in ('owner', 'editor', 'tax_professional') then raise exception '검토를 요청할 권한이 없어요'; end if;
    if st <> 'draft' then raise exception '이미 검토 중이거나 끝난 버전이에요'; end if;
  elsif v_kind = 'withdraw' then
    if r not in ('owner', 'editor') or st <> 'requested' then raise exception '취소할 수 있는 요청이 없어요'; end if;
  elsif v_kind in ('check_ok', 'check_issue', 'approve', 'reject') then
    if r not in ('tax_professional', 'reviewer') then raise exception '세무 전문가나 검토자만 할 수 있어요'; end if;
    if st <> 'requested' then raise exception '검토를 요청한 버전만 다룰 수 있어요'; end if;
    if v.created_by = auth.uid() then raise exception '자기가 만든 버전은 스스로 검토할 수 없어요'; end if;
    if v_kind like 'check%' and not exists (select 1 from jsonb_array_elements(v.payload->'checklist') c where c->>'key' = v_item) then raise exception '점검표에 없는 항목이에요'; end if;
    if v_kind in ('check_issue', 'reject') and length(trim(v_body)) = 0 then raise exception '이유를 적어 주세요'; end if;
    if v_kind = 'approve' then
      if jsonb_typeof(v.payload->'checklist') is distinct from 'array' then raise exception '점검표가 없는 버전은 승인할 수 없어요'; end if;
      select count(*) into left_items from jsonb_array_elements(v.payload->'checklist') c
        where coalesce((select e.kind from review_events e where e.version_id = vid and e.item = c->>'key' and e.kind in ('check_ok', 'check_issue') order by e.id desc limit 1), '') <> 'check_ok';
      if left_items > 0 then raise exception '아직 확인하지 않았거나 문제가 있는 항목이 %개 있어요', left_items; end if;
    end if;
  else raise exception '알 수 없는 기록이에요';
  end if;
  insert into review_events (version_id, family_id, kind, item, body, author, author_name, author_role)
    values (vid, v.family_id, v_kind, case when v_kind like 'check%' then v_item end, trim(v_body), auth.uid(), my_display_name(v.family_id), r) returning id into out_id;
  return out_id;
end $$;

-- 7. 읽기 전용 공유. 주소를 아는 사람만, 정해 둔 날까지 본다
create or replace function share_version(vid uuid, days integer default 14) returns text
language plpgsql security definer set search_path = public as $$
declare v plan_versions; token text := replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');
begin
  select * into v from plan_versions where id = vid;
  if v.id is null or workspace_role(v.family_id) is distinct from 'owner' then raise exception '관리자만 공유할 수 있어요'; end if;
  insert into share_links (version_id, family_id, token_hash, created_by, expires_at) values (vid, v.family_id, hash_text(token), auth.uid(), now() + make_interval(days => least(greatest(days, 1), 90)));
  return token;
end $$;
create or replace function revoke_share(sid uuid) returns void
language plpgsql security definer set search_path = public as $$
begin
  update share_links set revoked_at = now() where id = sid and workspace_role(family_id) = 'owner' and revoked_at is null;
  if not found then raise exception '취소할 수 있는 공유가 없어요'; end if;
end $$;
create or replace function open_share(token text) returns jsonb
language plpgsql security definer set search_path = public as $$
declare l share_links; v plan_versions;
begin
  select * into l from share_links where token_hash = hash_text(token);
  if l.id is null or l.revoked_at is not null or l.expires_at < now() then return null; end if;
  update share_links set opened = opened + 1 where id = l.id;
  select * into v from plan_versions where id = l.version_id;
  return jsonb_build_object('no', v.no, 'title', v.title, 'payload', v.payload - 'family', 'content_hash', v.content_hash, 'created_at', v.created_at, 'author_name', v.author_name, 'expires_at', l.expires_at, 'state', version_state(v.id),
    'decision', (select jsonb_build_object('kind', kind, 'body', body, 'author_name', author_name, 'author_role', author_role, 'created_at', created_at) from review_events where version_id = v.id and kind in ('approve', 'reject') order by id desc limit 1));
end $$;

do $$ declare f text; begin
  foreach f in array array['workspace_role(uuid)', 'my_display_name(uuid)', 'hash_text(text)', 'write_audit()', 'refuse_change()', 'invite_member(uuid, text)', 'accept_invite(text, text)', 'set_member_role(uuid, uuid, text)', 'list_people(uuid)',
    'my_workspaces()', 'version_state(uuid)', 'save_version(uuid, text, jsonb)', 'add_review(uuid, text, text, text)', 'share_version(uuid, integer)', 'revoke_share(uuid)', 'open_share(text)'] loop
    execute format('revoke execute on function %s from public, anon, authenticated', f);
  end loop;
  foreach f in array array['workspace_role(uuid)', 'invite_member(uuid, text)', 'accept_invite(text, text)', 'set_member_role(uuid, uuid, text)', 'list_people(uuid)', 'my_workspaces()',
    'save_version(uuid, text, jsonb)', 'add_review(uuid, text, text, text)', 'share_version(uuid, integer)', 'revoke_share(uuid)', 'open_share(text)'] loop
    execute format('grant execute on function %s to authenticated', f);
  end loop;
  grant execute on function open_share(text) to anon;
end $$;
