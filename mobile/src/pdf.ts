import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import { Linking, Platform } from 'react-native';
import { reportUrl, server } from '@/lib/succession/api';

/** PDF를 임시로 받아 공유 창을 띄우고, 창을 닫으면 지운다. */
export async function sharePdf(job: string, plan?: string) {
  const url = reportUrl(job, plan);
  if (Platform.OS === 'web') { await Linking.openURL(url); return; }
  const key = await server.token(), to = new File(Paths.cache, 'KYN_report.pdf');
  if (to.exists) to.delete();
  const file = await File.downloadFileAsync(url, to, { headers: key ? { Authorization: `Bearer ${key}` } : {} });
  try { await Sharing.shareAsync(file.uri, { mimeType: 'application/pdf' }); } finally { if (file.exists) file.delete(); }
}
