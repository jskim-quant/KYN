-- 보안과 자료 관리: 초대 코드 강화, 가족 표 권한, 내려받기, 삭제, 변경 이력 확대.
-- Supabase Dashboard > SQL Editor에서 004 다음에 한 번 실행한다. 다시 실행해도 된다. 가족·자산 자료는 지우지 않는다.
-- 지금까지 쓰던 6자리 초대 코드는 더 이상 쓸 수 없다. 이미 합류한 사람은 그대로 있다.

-- 1. 초대 코드. 전에는 6자리(약 1,600만 가지)에 기한과 시도 제한이 없어 대입으로 남의 가족에 들어올 수 있었다.
alter table families add column if not exists invite_expires_at timestamptz;
update families set invite_code = upper(replace(gen_random_uuid()::text, '-', '')) where length(invite_code) < 32;
create table if not exists join_attempts (
  user_id uuid references auth.users(id) on delete cascade not null,
  at      timestamptz not null default now()
);
create index if not exists join_attempts_user on join_attempts (user_id, at);
alter table join_attempts enable row level security;
revoke all on join_attempts from anon, authenticated;

create or replace function create_family(family_name text) returns json
language plpgsql security definer set search_path = public as $$
declare fid uuid; code text := upper(replace(gen_random_uuid()::text, '-', ''));
begin
  if auth.uid() is null then raise exception '로그인이 필요해요'; end if;
  if exists (select 1 from profiles where id = auth.uid() and family_id is not null) then raise exception '이미 연결된 가족이 있어요'; end if;
  insert into families (name, invite_code) values (left(coalesce(nullif(trim(family_name), ''), '우리 가족'), 100), code) returning id into fid;
  update profiles set family_id = fid, role = 'owner' where id = auth.uid();
  insert into macro_settings (family_id) values (fid);
  return json_build_object('family_id', fid);
end $$;

-- 실패를 기록해야 하므로 예외 대신 오류를 담아 돌려준다(예외를 던지면 기록도 되돌아간다)
create or replace function join_family(code text) returns json
language plpgsql security definer set search_path = public as $$
declare fid uuid;
begin
  if auth.uid() is null then return json_build_object('error', '로그인이 필요해요'); end if;
  perform 1 from profiles where id = auth.uid() for update;  -- 한 사람이 동시에 여러 번 시도하지 못하게
  delete from join_attempts where at < now() - interval '1 day';
  if (select count(*) from join_attempts where user_id = auth.uid() and at > now() - interval '1 hour') >= 10 then
    return json_build_object('error', '너무 많이 시도했어요. 한 시간 뒤에 다시 해 주세요');
  end if;
  if exists (select 1 from profiles where id = auth.uid() and family_id is not null) then return json_build_object('error', '이미 연결된 가족이 있어요'); end if;
  select id into fid from families where invite_code = upper(trim(code)) and invite_expires_at > now();
  if fid is null then
    insert into join_attempts (user_id) values (auth.uid());
    return json_build_object('error', '쓸 수 없는 초대 코드예요. 기한이 지났으면 새로 받아 주세요');
  end if;
  update profiles set family_id = fid, role = 'member' where id = auth.uid();
  insert into audit_log (family_id, actor, action, target) values (fid, auth.uid(), 'families:join', auth.uid()::text);
  return json_build_object('family_id', fid);
end $$;

create or replace function new_family_code(fid uuid) returns text
language plpgsql security definer set search_path = public as $$
declare code text := upper(replace(gen_random_uuid()::text, '-', ''));
begin
  if workspace_role(fid) is distinct from 'owner' then raise exception '관리자만 초대할 수 있어요'; end if;
  update families set invite_code = code, invite_expires_at = now() + interval '7 days' where id = fid;
  insert into audit_log (family_id, actor, action, target) values (fid, auth.uid(), 'families:code', '');
  return code;
end $$;

-- 2. 가족 표. 전에는 구성원 누구나 가족을 통째로 지울 수 있었고 초대 코드를 볼 수 있었다.
revoke all on families from anon, authenticated;
grant select (id, name, created_at, updated_at), update (name, updated_at) on families to authenticated;
drop policy if exists families_can_update on families;
create policy families_can_update on families as restrictive for update to authenticated using (workspace_role(id) in ('owner', 'editor'));

-- 가족 번호가 없는 지분 표에는 보기 전용 제한이 빠져 있었다
do $$ declare t text; parent text; key text; begin
  foreach t in array array['asset_shares', 'corp_shares'] loop
    if to_regclass(t) is null then continue; end if;
    if t = 'asset_shares' then parent := 'assets'; key := 'asset_id'; else parent := 'corporations'; key := 'corp_id'; end if;
    execute format('drop policy if exists %I on %I', t || '_can_insert', t);
    execute format('drop policy if exists %I on %I', t || '_can_update', t);
    execute format('drop policy if exists %I on %I', t || '_can_delete', t);
    execute format('create policy %I on %I as restrictive for insert to authenticated with check (exists (select 1 from %I p where p.id = %I and workspace_role(p.family_id) in (''owner'', ''editor'')))', t || '_can_insert', t, parent, key);
    execute format('create policy %I on %I as restrictive for update to authenticated using (exists (select 1 from %I p where p.id = %I and workspace_role(p.family_id) in (''owner'', ''editor'')))', t || '_can_update', t, parent, key);
    execute format('create policy %I on %I as restrictive for delete to authenticated using (exists (select 1 from %I p where p.id = %I and workspace_role(p.family_id) in (''owner'', ''editor'')))', t || '_can_delete', t, parent, key);
  end loop;
  -- 로그인하지 않은 사람은 어떤 표도 만질 일이 없다
  foreach t in array array['profiles', 'family_members', 'assets', 'asset_shares', 'past_gifts', 'transfer_plans', 'corporations', 'corp_shares', 'debts', 'macro_settings', 'planner_state'] loop
    if to_regclass(t) is null then continue; end if;
    execute format('revoke all on %I from anon', t);
    execute format('revoke truncate on %I from authenticated', t);
  end loop;
  -- 3. 변경 이력을 남기는 표를 넓힌다
  foreach t in array array['past_gifts', 'transfer_plans', 'corporations', 'debts'] loop
    if to_regclass(t) is null then continue; end if;
    execute format('drop trigger if exists audit on %I', t);
    execute format('create trigger audit after insert or update or delete on %I for each row execute function write_audit()', t);
  end loop;
end $$;

-- 4. 내려받기. 우리 가족 자료 전부를 한 파일로. 내려받았다는 사실도 이력에 남긴다
create or replace function export_family(fid uuid) returns jsonb
language plpgsql security definer set search_path = public as $$
declare r text := workspace_role(fid); out jsonb; t text; rows jsonb;
begin
  if r is null or r not in ('owner', 'editor') then raise exception '자료를 내려받을 권한이 없어요'; end if;
  out := jsonb_build_object('kyn_backup', 1, 'exported_at', now(), 'family', (select jsonb_build_object('id', id, 'name', name, 'created_at', created_at) from families where id = fid));
  foreach t in array array['family_members', 'assets', 'past_gifts', 'transfer_plans', 'corporations', 'debts', 'macro_settings', 'planner_state', 'plan_versions', 'review_events'] loop
    if to_regclass(t) is null then continue; end if;
    execute format('select coalesce(jsonb_agg(to_jsonb(x)), ''[]'') from %I x where family_id = $1', t) into rows using fid;
    out := out || jsonb_build_object(t, rows);
  end loop;
  out := out || jsonb_build_object(
    'asset_shares', (select coalesce(jsonb_agg(to_jsonb(x)), '[]') from asset_shares x join assets a on a.id = x.asset_id where a.family_id = fid),
    'corp_shares', (select coalesce(jsonb_agg(to_jsonb(x)), '[]') from corp_shares x join corporations c on c.id = x.corp_id where c.family_id = fid),
    'people', (select coalesce(jsonb_agg(to_jsonb(p)), '[]') from list_people(fid) p));
  if r = 'owner' then out := out || jsonb_build_object('audit_log', (select coalesce(jsonb_agg(to_jsonb(x)), '[]') from audit_log x where family_id = fid)); end if;
  insert into audit_log (family_id, actor, action, target) values (fid, auth.uid(), 'families:export', '');
  return out;
end $$;

-- 5. 삭제. 되돌릴 수 없으므로 가족 이름을 그대로 적어야 한다
create or replace function delete_family(fid uuid, typed_name text) returns void
language plpgsql security definer set search_path = public as $$
begin
  if workspace_role(fid) is distinct from 'owner' then raise exception '관리자만 지울 수 있어요'; end if;
  if (select trim(name) from families where id = fid) is distinct from trim(typed_name) then raise exception '가족 이름이 달라요'; end if;
  update profiles set family_id = null, role = 'member' where family_id = fid;
  delete from families where id = fid;      -- 자산, 계획, 버전, 검토 기록, 초대, 공유 주소가 함께 지워진다
  delete from audit_log where family_id = fid;
end $$;
create or replace function leave_family(fid uuid) returns void
language plpgsql security definer set search_path = public as $$
begin
  if workspace_role(fid) is null then raise exception '함께 보는 가족이 아니에요'; end if;
  if workspace_role(fid) = 'owner' then raise exception '관리자는 나갈 수 없어요. 가족 자료를 지워 주세요'; end if;
  delete from workspace_members where family_id = fid and user_id = auth.uid();
  update profiles set family_id = null, role = 'member' where id = auth.uid() and family_id = fid;
end $$;
create or replace function delete_account() returns void
language plpgsql security definer set search_path = public as $$
declare me uuid := auth.uid();
begin
  if me is null then raise exception '로그인이 필요해요'; end if;
  if exists (select 1 from profiles where id = me and family_id is not null and role in ('owner', 'admin')) then raise exception '관리하는 가족 자료를 먼저 지워 주세요'; end if;
  delete from auth.users where id = me;  -- 프로필, 권한, 시도 기록이 함께 지워진다
  update audit_log set actor = null, target = case when target = me::text then '' else target end where actor = me or target = me::text;
end $$;

do $$ declare f text; begin
  foreach f in array array['create_family(text)', 'join_family(text)', 'new_family_code(uuid)', 'export_family(uuid)', 'delete_family(uuid, text)', 'leave_family(uuid)', 'delete_account()'] loop
    execute format('revoke execute on function %s from public, anon', f);
    execute format('grant execute on function %s to authenticated', f);
  end loop;
end $$;
