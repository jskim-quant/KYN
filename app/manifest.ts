import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'KYN 가족 자산승계',
    short_name: 'KYN',
    description: '가족 자산승계 의사결정 엔진',
    lang: 'ko',
    start_url: '/dashboard/succession',
    display: 'standalone',
    background_color: '#FFFFFF',
    theme_color: '#1C1D1F',
    icons: [
      { src: '/kyn-icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/kyn-icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
  };
}
