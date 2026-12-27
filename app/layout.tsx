import type { Metadata, Viewport } from 'next';
import '@fontsource-variable/noto-sans-kr';
import '@fontsource-variable/noto-serif-kr';
import './globals.css';
import ServiceWorker from './ServiceWorker';

// 글꼴은 직접 싣는다. 빌드할 때도 볼 때도 Google에 접속하지 않는다
const fonts = { '--font-kyn-sans': "'Noto Sans KR Variable'", '--font-kyn-serif': "'Noto Serif KR Variable'" } as React.CSSProperties;

export const metadata: Metadata = {
  title: 'KYN — 부의 이전, 설계하는 가족',
  description: '가족 자산 이전 설계 엔진 — 상속·증여 전략 최적화',
  appleWebApp: { capable: true, title: 'KYN', statusBarStyle: 'default' },
  icons: {
    icon: [
      { url: '/icon.svg', type: 'image/svg+xml' },
      { url: '/icon.png', sizes: '32x32', type: 'image/png' },
    ],
    shortcut: '/favicon.ico',
    apple: '/apple-icon.png',
  },
};

export const viewport: Viewport = { themeColor: '#1C1D1F', width: 'device-width', initialScale: 1, viewportFit: 'cover' };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body style={fonts}>{children}<ServiceWorker /></body>
    </html>
  );
}
