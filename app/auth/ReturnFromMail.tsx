'use client';
import { useEffect } from 'react';

/** Supabase의 Redirect URLs에 재설정 주소가 없으면 메일 주소가 첫 화면으로 돌아온다. 그때 재설정 화면으로 넘긴다. */
export default function ReturnFromMail() {
  useEffect(() => {
    const { search, hash } = window.location, q = new URLSearchParams(search), h = new URLSearchParams(hash.slice(1));
    if (q.has('code') || h.get('type') === 'recovery' || q.get('error') === 'access_denied') window.location.replace(`/auth/reset${search}${hash}`);
  }, []);
  return null;
}
