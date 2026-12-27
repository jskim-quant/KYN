import 'react-native-url-polyfill/auto';
import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

const SIZE = 1800; // iOS 키체인과 Android 키스토어는 한 칸에 2KB쯤만 받는다
/** 로그인 열쇠는 기기의 보안 저장소에만 둔다. 웹 미리보기에서는 저장하지 않는다. */
const vault = {
  async getItem(k: string) {
    const n = Number(await SecureStore.getItemAsync(`${k}.n`));
    if (!n) return null;
    const parts = await Promise.all(Array.from({ length: n }, (_, i) => SecureStore.getItemAsync(`${k}.${i}`)));
    return parts.some((x) => x === null) ? null : parts.join('');
  },
  async setItem(k: string, v: string) {
    const old = Number(await SecureStore.getItemAsync(`${k}.n`)) || 0, n = Math.ceil(v.length / SIZE);
    const opt = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };
    for (let i = 0; i < n; i++) await SecureStore.setItemAsync(`${k}.${i}`, v.slice(i * SIZE, (i + 1) * SIZE), opt);
    await SecureStore.setItemAsync(`${k}.n`, String(n), opt);
    for (let i = n; i < old; i++) await SecureStore.deleteItemAsync(`${k}.${i}`);
  },
  async removeItem(k: string) {
    const n = Number(await SecureStore.getItemAsync(`${k}.n`)) || 0;
    for (let i = 0; i < n; i++) await SecureStore.deleteItemAsync(`${k}.${i}`);
    await SecureStore.deleteItemAsync(`${k}.n`);
  },
};
const url = process.env.EXPO_PUBLIC_SUPABASE_URL, key = process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY;
export const db: SupabaseClient | null = url && key ? createClient(url, key, { auth: { storage: Platform.OS === 'web' ? undefined : vault, persistSession: Platform.OS !== 'web', autoRefreshToken: true, detectSessionInUrl: false } }) : null;
export const HOME = (process.env.EXPO_PUBLIC_KYN_URL ?? 'http://localhost:3000').replace(/\/$/, '');
