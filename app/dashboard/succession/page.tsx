'use client';
import Workspace from '@/components/succession/Workspace';
import { createClient } from '@/lib/supabase';
import { fromSupabase } from '@/lib/succession/from-supabase';

async function load() {
  const supabase = createClient();
  const { data: profile } = await supabase.from('profiles').select('family_id').single();
  if (!profile?.family_id) return null;
  const [members, assets] = await Promise.all([
    supabase.from('family_members').select('id, name, relation, age, annual_income, cash_hold, total_debt').eq('family_id', profile.family_id),
    supabase.from('assets').select('id, name, asset_type, owner_member_id, current_value, acquisition_cost, acquisition_date, annual_yield_pct, annual_tax, loan_amount, loan_rate_pct, expected_growth_pct').eq('family_id', profile.family_id),
  ]);
  if (members.error || assets.error) throw new Error('저장된 가족·자산 정보를 불러오지 못했습니다');
  return fromSupabase(members.data ?? [], assets.data ?? [], new Date().getFullYear() + (new Date().getMonth() >= 9 ? 1 : 0));
}

export default function SuccessionPage() {
  return <Workspace load={load} />;
}
