/** 로그인 오류를 원인대로 말한다. 연결이 끊긴 것을 비밀번호가 틀렸다고 하지 않는다. */
export function loginError(e: { status?: number; code?: string } | null | undefined): string {
  if (e?.code === 'invalid_credentials') return '이메일 또는 비밀번호가 올바르지 않아요.';
  if (e?.code === 'email_not_confirmed') return '이메일 확인이 끝나지 않았어요. 가입할 때 받은 메일의 주소를 열어 주세요.';
  if (e?.status === 429) return '너무 여러 번 시도했어요. 잠시 후 다시 해 주세요.';
  if (!e?.status) return '인터넷에 연결되지 않아 로그인하지 못했어요. 비밀번호 문제가 아니에요. 연결을 확인하고 다시 해 주세요.';
  return e.status >= 500 ? '로그인 서버가 응답하지 않아요. 비밀번호 문제가 아니에요. 잠시 후 다시 해 주세요.' : '이메일 또는 비밀번호가 올바르지 않아요.';
}
