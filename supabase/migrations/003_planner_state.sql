-- 승계 계획 저장: 상세 입력(가족관계, 지분, 법인, 조건)과 실행하기로 고른 전략.
-- Supabase Dashboard > SQL Editor에서 한 번 실행한다. 기존 표는 바꾸지 않는다.
create table if not exists planner_state (
  family_id   uuid references families(id) on delete cascade primary key,
  family      jsonb,
  selection   jsonb,
  updated_at  timestamptz not null default now()
);
alter table planner_state enable row level security;
drop policy if exists "planner_state_policy" on planner_state;
create policy "planner_state_policy" on planner_state
  for all to authenticated
  using (family_id = get_my_family_id())
  with check (family_id = get_my_family_id());
