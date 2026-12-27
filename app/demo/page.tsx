import type { Metadata } from 'next';
import Workspace from '@/components/succession/Workspace';

export const metadata: Metadata = { title: 'KYN — 자산승계 엔진 데모 (합성 데이터)' };

export default function DemoPage() {
  return <Workspace />;
}
