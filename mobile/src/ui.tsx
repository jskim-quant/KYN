import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, TextInput, useWindowDimensions, View, type TextProps } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Svg, { Line, Path, Text as Tag } from 'react-native-svg';
import { eok } from '@/lib/succession/format';
import type { Projection } from '@/lib/planner/types';
import { useKyn } from './state';

export const C = { navy: '#1B2A41', ink: '#1C1D1F', soft: '#4B4D52', line: 'rgba(20,21,24,0.12)', ground: '#F4F4F5', paper: '#FFFFFF', act: '#17694C', tint: '#E8F1ED', gold: '#A97C1E', ivory: '#F6F0E4', blue: '#2F5C9E', red: '#8C3A2C' };
export const T = ({ s, b, c, style, ...x }: TextProps & { s?: number; b?: boolean; c?: string }) => <Text {...x} style={[{ fontSize: s ?? 15, lineHeight: (s ?? 15) * 1.5, color: c ?? C.ink, fontWeight: b ? '700' : '400' }, style]} />;
export const H = (x: TextProps) => <T s={19} b accessibilityRole="header" {...x} />;

export function Screen({ title, children }: { title: string; children: React.ReactNode }) {
  const top = useSafeAreaInsets().top, k = useKyn();
  return (
    <ScrollView style={{ backgroundColor: C.ground }} contentContainerStyle={{ paddingBottom: 32 }} keyboardShouldPersistTaps="handled">
      <View style={{ backgroundColor: C.navy, paddingTop: top + 14, paddingHorizontal: 20, paddingBottom: 14 }}><T s={20} b c="#fff" accessibilityRole="header">{title}</T>
        <T s={13} c="#C9D0DC">{k.who === 'demo' ? '예시 가족이에요. 고쳐도 저장되지 않아요' : k.name}</T></View>
      {!!k.error && <Pressable onPress={k.clear} accessibilityRole="alert" style={{ backgroundColor: '#F6EAE7', padding: 16 }}><T s={14} c={C.red}>{k.error}</T></Pressable>}
      {children}
    </ScrollView>);
}
export const Card = ({ children }: { children: React.ReactNode }) => <View style={u.card}>{children}</View>;
export function Btn({ label, onPress, quiet, off }: { label: string; onPress: () => void; quiet?: boolean; off?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled: !!off }} disabled={off} onPress={onPress} style={({ pressed }) => [u.btn, quiet && u.quiet, (off || pressed) && { opacity: off ? 0.4 : 0.75 }]}><T s={16} b c={quiet ? C.ink : '#fff'}>{label}</T></Pressable>;
}
export const Row = ({ a, b, note }: { a: string; b: string; note?: string }) => <View style={u.row}><View style={{ flex: 1 }}><T c={C.soft} s={14}>{a}</T>{note && <T s={12} c={C.soft}>{note}</T>}</View><T b style={{ fontVariant: ['tabular-nums'], textAlign: 'right', maxWidth: '60%' }}>{b}</T></View>;
export const Warn = ({ children }: { children: React.ReactNode }) => <View style={{ backgroundColor: C.ivory, padding: 14, marginTop: 12 }}><T s={14}>{children}</T></View>;
export function Input({ label, value, onChange, ...x }: { label: string; value: string; onChange: (v: string) => void } & Omit<React.ComponentProps<typeof TextInput>, 'value' | 'onChange'>) {
  const [on, setOn] = useState(false);
  return <View style={{ marginTop: 12 }}><T s={13} c={C.soft}>{label}</T><TextInput accessibilityLabel={label} value={value} onChangeText={onChange} onFocus={() => setOn(true)} onBlur={() => setOn(false)} style={[u.input, on && { borderColor: C.act }]} {...x} /></View>;
}
/** 순자산 전망. 띠는 100가지 중 90가지가 들어가는 범위 */
export function Fan({ p }: { p: Projection }) {
  const W = Math.min(useWindowDimensions().width, 640) - 40, H0 = 170, L = 44, f = p.fan, hi = Math.max(...f.map((x) => x.p95));
  const X = (i: number) => L + (i * (W - L - 6)) / (f.length - 1), Y = (v: number) => 146 - (Math.max(v, 0) / hi) * 136;
  const line = (k: 'p50') => f.map((x, i) => `${i ? 'L' : 'M'}${X(i)},${Y(x[k])}`).join('');
  return <View accessible accessibilityLabel={`${f[f.length - 1].year}년 순자산 가운데 값 ${eok(f[f.length - 1].p50)}, 범위 ${eok(f[f.length - 1].p5)}에서 ${eok(f[f.length - 1].p95)}`}><Svg width={W} height={H0}>
    {[0, 0.5, 1].map((q) => <Line key={q} x1={L} x2={W} y1={Y(hi * q)} y2={Y(hi * q)} stroke={C.line} />)}{[0.5, 1].map((q) => <Tag key={q} x={L - 6} y={Y(hi * q) + 4} fontSize={11} fill={C.soft} textAnchor="end">{eok(hi * q, 0)}</Tag>)}
    <Path d={`${f.map((x, i) => `${i ? 'L' : 'M'}${X(i)},${Y(x.p95)}`).join('')}${[...f].reverse().map((x, i) => `L${X(f.length - 1 - i)},${Y(x.p5)}`).join('')}Z`} fill={C.blue} opacity={0.15} />
    <Path d={line('p50')} stroke={C.blue} strokeWidth={2} fill="none" />
    {[0, Math.floor((f.length - 1) / 2), f.length - 1].map((i, j) => <Tag key={i} x={X(i)} y={H0 - 6} fontSize={11} fill={C.soft} textAnchor={(['start', 'middle', 'end'] as const)[j]}>{f[i].year}</Tag>)}</Svg></View>;
}
export const u = StyleSheet.create({
  card: { backgroundColor: C.paper, padding: 20, marginTop: 10 },
  btn: { backgroundColor: C.act, minHeight: 50, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 18, marginTop: 14 },
  quiet: { backgroundColor: C.paper, borderWidth: 1, borderColor: 'rgba(20,21,24,0.25)' },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 16, paddingVertical: 11, borderTopWidth: 1, borderTopColor: C.line },
  input: { borderWidth: 1, borderColor: 'rgba(20,21,24,0.25)', minHeight: 48, paddingHorizontal: 12, fontSize: 16, color: C.ink, backgroundColor: C.paper, marginTop: 4 },
});
