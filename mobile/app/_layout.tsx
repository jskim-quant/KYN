import { Tabs } from 'expo-router';
import * as ScreenCapture from 'expo-screen-capture';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { AppState, Platform, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import Svg, { Path } from 'react-native-svg';
import { Provider } from '~/state';
import { C, T } from '~/ui';

const TAB: [string, string, string][] = [['index', '홈', 'M4 11 12 4l8 7v9h-5v-6H9v6H4z'], ['assets', '자산', 'M4 7h16v13H4zM8 7V4h8v3M4 12h16'], ['plan', '전략', 'M5 20V11h3.5v9zM10.2 20V4h3.6v16zM15.5 20v-6H19v6z'], ['report', '리포트', 'M6 3h9l4 4v14H6zM9 12h7M9 16h7'], ['more', '더보기', 'M4 7h16M4 12h16M4 17h16']];

/** 앱 전환 화면에 재산이 보이지 않게 가린다 */
function Cover() {
  const [away, setAway] = useState(false);
  useEffect(() => { const s = AppState.addEventListener('change', (x) => setAway(x !== 'active')); return () => s.remove(); }, []);
  useEffect(() => { if (Platform.OS === 'android') void ScreenCapture.preventScreenCaptureAsync(); }, []);
  return away && Platform.OS !== 'web' ? <View style={{ position: 'absolute', inset: 0, backgroundColor: C.navy, alignItems: 'center', justifyContent: 'center' }}><T s={28} b c="#fff">KYN</T></View> : null;
}
export default function Layout() {
  const foot = useSafeAreaInsets().bottom;
  return (
    <Provider><StatusBar style="light" />
      <Tabs screenOptions={{ headerShown: false, tabBarActiveTintColor: C.act, tabBarInactiveTintColor: C.soft, tabBarLabelStyle: { fontSize: 12, lineHeight: 16 }, tabBarStyle: { height: 60 + foot, paddingTop: 4 } }}>
        {TAB.map(([name, title, d]) => <Tabs.Screen key={name} name={name} options={{ title, tabBarIcon: ({ color }) => <Svg width={22} height={22} viewBox="0 0 24 24"><Path d={d} stroke={color as string} strokeWidth={1.7} fill="none" /></Svg> }} />)}
      </Tabs><Cover /></Provider>);
}
