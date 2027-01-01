import type { Metadata } from 'next';
import PlannerProvider from '@/components/planner/Provider';
import Shell from '@/components/planner/Shell';

export const metadata: Metadata = { title: 'KYN 둘러보기' };

export default function Layout({ children }: { children: React.ReactNode }) {
  return <PlannerProvider demo><Shell>{children}</Shell></PlannerProvider>;
}
