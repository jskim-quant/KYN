import { useRouter } from 'expo-router';
import { won } from '@/lib/succession/tone';
import { josa, tasks } from '@/lib/planner/tasks';
import { useKyn } from '~/state';
import { Btn, C, Card, Fan, H, Row, Screen, T, Warn } from '~/ui';

export default function Home() {
  const k = useKyn(), go = useRouter(), x = k.snapshot, sheet = x?.balance_sheet.consolidated ?? {};
  const worst = [...(x?.deaths ?? [])].sort((a, b) => b.tax_both - a.tax_both)[0], far = x?.projection;
  const next = k.selection ? tasks(k.selection).find((t) => !k.selection!.progress[t.key]?.done) : null;
  const risk = [
    ...(k.stale ? ['가족·자산이 바뀌었어요. 고른 계획을 다시 계산해 주세요.'] : []),
    ...(far && far.p_shortfall > 0.2 ? [`그대로 두면 세금이나 생활비를 낼 돈이 모자랄 확률이 ${Math.round(far.p_shortfall * 100)}%예요.`] : []),
    ...(worst && worst.gap > 1e6 ? [`${josa(worst.name, '이/가')} 먼저 사망하면 상속세를 낼 현금이 ${won(worst.gap)} 모자라요.`] : []),
  ];
  return (
    <Screen title="홈">
      <Card><T c={C.soft}>가족 순자산</T><T s={34} b style={{ fontVariant: ['tabular-nums'] }}>{x ? won(sheet.net_worth ?? 0) : k.blocks.length ? '입력이 더 필요해요' : '계산 중'}</T>
        {x && <><Row a="바로 쓸 수 있는 돈" b={won((sheet.cash ?? 0) + (sheet.financial ?? 0))} /><Row a="빚" b={won((sheet.loans ?? 0) + (sheet.deposits ?? 0))} />
          <Row a="지금 상속되면 낼 세금" b={worst ? won(worst.tax_both) : '없어요'} note={worst?.spouse_id ? '배우자 상속까지 더한 예상' : undefined} /></>}
        {k.blocks.map((b) => <Warn key={b}>{b}</Warn>)}</Card>
      {risk.length > 0 && <Card><H>살펴볼 위험</H>{risk.map((r) => <Warn key={r}>{r}</Warn>)}</Card>}
      <Card><H>{next ? '다음 할 일' : k.selection ? '계획한 일을 모두 마쳤어요' : '이 세금, 줄일 수 있을까요?'}</H>
        {next ? <><T s={17} b style={{ marginTop: 8 }}>{next.title}</T><T c={C.soft} s={14}>{next.conditional ? '조건이 맞으면 실행해요' : `${next.year}년 예정`}, {won(next.amount)}</T></> : !k.selection && <T c={C.soft} s={14}>증여, 매매, 대여, 가족법인을 섞어 보고 그대로 두는 것과 비교해요.</T>}
        <Btn label={next || k.selection ? '계획 보기' : '줄일 방법 찾기'} onPress={() => go.push(k.selection ? '/report' : '/plan')} /></Card>
      {far && <Card><H>그대로 두면 순자산은</H><T s={13} c={C.soft} style={{ marginBottom: 8 }}>선은 가운데 값, 띠는 100가지 중 90가지가 들어가는 범위예요. 전망이 아니라 가정한 값의 결과예요.</T><Fan p={far} /></Card>}
    </Screen>);
}
