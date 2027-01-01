import PlannerProvider from '@/components/planner/Provider';
import Shell from '@/components/planner/Shell';

export default function Layout({ children }: { children: React.ReactNode }) {
  return <PlannerProvider><Shell>{children}</Shell></PlannerProvider>;
}
