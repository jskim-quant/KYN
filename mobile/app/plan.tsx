import { useState } from 'react';
import { ActivityIndicator, Pressable, View } from 'react-native';
import { eok, pct, signed } from '@/lib/succession/format';
import { goals } from '@/lib/succession/frontier';
import { brief, lensOptions } from '@/lib/succession/brief';
import { planName, soft, won } from '@/lib/succession/tone';
import type { PlanRow } from '@/lib/succession/types';
import { useKyn } from '~/state';
import { Btn, C, Card, H, Row, Screen, T, Warn } from '~/ui';

export default function Plan() {
  const k = useKyn(), r = k.done?.result, [id, setId] = useState('');
  const list: { plan_id: string; title: string }[] = [];
  if (r) [...lensOptions(r), ...goals(r)].forEach((x) => { if (!list.some((y) => y.plan_id === x.plan_id) && x.plan_id !== r.benchmark_id && r.plans.find((p) => p.id === x.plan_id)?.status === 'beneficial') list.push(x); });
  const top = r?.frontier?.lenses?.picks.tax; // 웹과 같이 세금 줄이기를 먼저 보인다
  list.sort((a, b) => Number(b.plan_id === top) - Number(a.plan_id === top));
  const plan = r?.plans.find((p) => p.id === (list.some((x) => x.plan_id === id) ? id : list[0]?.plan_id)), hold = r?.plans.find((p) => p.id === r.benchmark_id);
  const call = (p: PlanRow) => planName(p, r!.detail, r!.names, r!.benchmark_id);
  return (
    <Screen title="전략">
      {k.stage ? <Card><H>줄일 방법을 찾고 있어요</H><T c={C.soft} style={{ marginTop: 6 }}>{soft(k.stage)} 중이에요. 계산은 서버가 하고 보통 2~3분 걸려요.</T><ActivityIndicator style={{ marginTop: 20 }} color={C.act} /><Btn quiet label="계산 멈추기" onPress={k.stop} /></Card>
        : (!r || !k.fresh) && <Card><H>{r ? '자산이 바뀌었어요' : '세금을 줄일 방법을 찾아요'}</H><T c={C.soft} s={14} style={{ marginTop: 6 }}>그대로 두는 것보다 나을 때만 추천해요. 받을 사람과 팔지 않을 자산은 웹에서 정한 대로 계산해요.</T>{k.blocks.map((b) => <Warn key={b}>{b}</Warn>)}
          <Btn label={r ? '다시 계산하기' : '줄일 방법 찾기'} off={k.blocks.length > 0 || !k.family} onPress={k.run} /></Card>}
      {r && k.fresh && !list.length && <Card><H>지금은 그대로 두는 게 나아요</H><T c={C.soft} s={14} style={{ marginTop: 6 }}>{r.meta.evaluations.toLocaleString()}번 계산했지만 뚜렷하게 나은 방법이 없었어요.</T></Card>}
      {r && plan && k.fresh && <>
        <Card><H>방법 {list.length}가지</H>{list.map((x) => { const p = r.plans.find((q) => q.id === x.plan_id)!, on = p.id === plan.id; return (
          <Pressable key={x.plan_id} accessibilityRole="button" accessibilityState={{ selected: on }} onPress={() => setId(p.id)} style={{ borderWidth: on ? 2 : 1, borderColor: on ? C.act : 'rgba(20,21,24,0.2)', backgroundColor: on ? C.tint : C.paper, padding: 14, marginTop: 10 }}>
            <T s={13} c={C.soft}>{x.title}</T><T b>{call(p)}</T><T s={14} c={C.act} b>세금 {signed(p.metrics.tax_vs_hold)}, 순자산 {signed(p.metrics.wealth_vs_hold)}</T></Pressable>); })}</Card>
        <One key={plan.id} plan={plan} hold={hold!} name={call(plan)} /></>}
    </Screen>);
}
function One({ plan, hold, name }: { plan: PlanRow; hold: PlanRow; name: string }) {
  const k = useKyn(), r = k.done!.result, b = brief(r, plan), m = plan.metrics, mine = k.selection?.plan.id === plan.id && k.selection.scenario_id === r.meta.scenario_id;
  return (
    <><Card><T c={C.soft}>{name}</T><T s={26} b c={C.act}>세금 평균 {won(-m.tax_vs_hold)} 줄어요</T>
      <Row a="예상 총세금" b={eok(m.tax_pv)} note={`그대로 두면 ${eok(hold.metrics.tax_pv)}`} /><Row a="마지막 순자산" b={eok(m.wealth_mean)} note={`그대로 두면 ${eok(hold.metrics.wealth_mean)}`} /><Row a="돈이 모자랄 확률" b={pct(m.p_shortfall)} note={`그대로 두면 ${pct(hold.metrics.p_shortfall)}`} /><Row a="필요한 현금" b={b.cash.text} />
      <T s={13} c={C.soft} style={{ marginTop: 8 }}>여러 상황을 계산한 예상치라 실제와 다를 수 있어요.</T>
      <Btn label={mine ? '이 방법으로 하고 있어요' : '이 방법으로 하기'} off={mine} onPress={() => k.choose(plan)} /></Card>
      <Card><H>이렇게 진행해요</H>{plan.steps.map((x, i) => <Row key={i} a={x.trigger ? '조건부' : `${x.year}년`} b={x.text} />)}</Card>
      <Card><H>{b.feasible.text}</H>{b.feasible.reasons.map((x) => <T key={x} s={14} style={{ marginTop: 6 }}>• {x}</T>)}</Card>
      <Card><H>실패할 가능성</H>{b.fail.map((x) => <T key={x} s={14} style={{ marginTop: 6 }}>• {x}</T>)}</Card>
      <View /></>);
}
