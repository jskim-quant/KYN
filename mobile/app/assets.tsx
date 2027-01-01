import { useState } from 'react';
import { Pressable, View } from 'react-native';
import type { Asset } from '@/lib/succession/types';
import { EOK, eok } from '@/lib/succession/format';
import { netWorth } from '@/lib/planner/family';
import { useKyn } from '~/state';
import { Btn, C, Card, H, Input, Row, Screen, T } from '~/ui';

function Edit({ a, done }: { a: Asset; done: () => void }) {
  const k = useKyn(), [v, setV] = useState(String(a.market_value / EOK)), [g, setG] = useState(String(+(a.price.mu * 100).toFixed(2)));
  const price = Number(v), mu = Number(g), ok = Number.isFinite(price) && price > 0 && Number.isFinite(mu) && Math.abs(mu) <= 30;
  return <View style={{ paddingBottom: 16 }}><Input label="지금 시세 (억원)" value={v} onChange={setV} keyboardType="decimal-pad" /><Input label="해마다 오르는 비율 (%)" value={g} onChange={setG} keyboardType="numbers-and-punctuation" />
    {!!a.tax_value && <T s={13} c={C.soft} style={{ marginTop: 8 }}>세법상 평가액은 {eok(a.tax_value)} 그대로예요. 바꾸려면 웹의 가족·자산에서 고쳐 주세요.</T>}
    <Btn label="바꾸기" off={!ok} onPress={() => { k.edit({ ...k.family!, assets: k.family!.assets.map((x) => (x.id === a.id ? { ...x, market_value: Math.round(price * EOK), price: { ...x.price, mu: mu / 100 } } : x)) }); done(); }} /></View>;
}
export default function Assets() {
  const k = useKyn(), f = k.family, [open, setOpen] = useState('');
  if (!f) return <Screen title="자산"><Card><T>가족 정보를 불러오고 있어요.</T></Card></Screen>;
  const worth = netWorth(f), who = (id: string) => [...f.members, ...(f.corporations ?? [])].find((m) => m.id === id)?.name ?? '';
  return (
    <Screen title="자산">
      {k.dirty && <Card><T b>아직 저장하지 않았어요</T><Btn label={k.saving ? '저장 중' : '저장하기'} off={k.saving} onPress={k.save} /></Card>}
      <Card><H>자산</H>{f.assets.map((a) => <View key={a.id}><Pressable accessibilityRole="button" accessibilityLabel={`${a.name} ${eok(a.market_value)} 고치기`} onPress={() => setOpen(open === a.id ? '' : a.id)}><Row a={a.name} b={eok(a.market_value)} note={`${a.holdings.map((h) => `${who(h.owner_id)} ${Math.round(h.share * 100)}%`).join(', ')}. 눌러서 고치기`} /></Pressable>{open === a.id && <Edit a={a} done={() => setOpen('')} />}</View>)}</Card>
      <Card><H>가족</H>{f.members.map((m) => <Row key={m.id} a={m.name} b={eok(worth[m.id] ?? 0)} note={`${m.birth_year}년생${m.spouse_id ? `, 배우자 ${who(m.spouse_id)}` : ''}`} />)}
        {(f.corporations ?? []).map((c) => <Row key={c.id} a={c.name} b={eok(c.cash)} note="법인이 가진 현금" />)}
        <T s={13} c={C.soft} style={{ marginTop: 10 }}>사람을 더하거나 지우는 일은 웹의 가족·자산에서 해요.</T></Card>
    </Screen>);
}
