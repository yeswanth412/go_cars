export function generateRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `req_${crypto.randomUUID().replace(/-/g, '').slice(0, 8)}`;
  }
  return `req_${Math.random().toString(36).substring(2, 10)}`;
}

export function generateIdempotencyKey(prefix: string = 'pay'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}_${crypto.randomUUID().replace(/-/g, '')}`;
  }
  return `${prefix}_${Math.random().toString(36).substring(2, 15)}_${Date.now()}`;
}
