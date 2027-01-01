'use client';
import { useEffect, useRef } from 'react';
import { createClient } from '@/lib/supabase';
import { expired, forget, touch } from '@/lib/planner/session';

/** 정해 둔 시간 동안 쓰지 않으면 저장하고 로그아웃한다. 계산이 도는 동안은 쓰는 것으로 본다. */
export default function IdleGuard({ busy, dirty, save }: { busy: boolean; dirty: boolean; save: () => Promise<boolean> }) {
  const now = useRef({ busy, dirty, save });
  useEffect(() => { now.current = { busy, dirty, save }; });
  useEffect(() => {
    let last = 0, done = false;
    const check = async () => {
      if (done || !expired()) return false;
      done = true;
      if (now.current.dirty && !(await now.current.save())) { done = false; return false; } // 저장하지 못하면 내용을 잃지 않게 남아 있는다
      await createClient().auth.signOut({ scope: 'local' }).catch(() => undefined);
      forget(); window.location.replace('/auth/login?idle=1');
      return true;
    };
    const use = () => { const t = Date.now(); if (t - last > 5000) { last = t; if (!expired(t)) touch(t); else void check(); } };
    const see = () => { if (document.visibilityState === 'visible') void check(); };
    void check().then((out) => { if (!out && !expired()) touch(); });
    const timer = setInterval(() => { if (now.current.busy && !expired()) touch(); else void check(); }, 15_000);
    const on = ['pointerdown', 'keydown', 'scroll', 'touchstart'] as const;
    on.forEach((e) => window.addEventListener(e, use, { passive: true })); document.addEventListener('visibilitychange', see);
    return () => { clearInterval(timer); on.forEach((e) => window.removeEventListener(e, use)); document.removeEventListener('visibilitychange', see); };
  }, []);
  return null;
}
