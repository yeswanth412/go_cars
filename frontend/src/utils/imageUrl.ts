/**
 * Resolves the backend API base URL and prepends https:// for bare hostnames
 * (e.g. Render Blueprint `fromService` host values).
 */
export function getApiBaseUrl(): string {
  const globalProc = typeof globalThis !== 'undefined' ? (globalThis as Record<string, any>).process : undefined;
  const envBase =
    (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_BASE_URL) ||
    (globalProc && globalProc.env && globalProc.env.VITE_API_BASE_URL);
  const trimmed = typeof envBase === 'string' ? envBase.trim().replace(/\/+$/, '') : '';
  if (!trimmed) {
    if (typeof window !== 'undefined' && window.location?.hostname === '127.0.0.1') {
      return 'http://127.0.0.1:8000';
    }
    return 'http://localhost:8000';
  }
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed;
  }
  return `https://${trimmed}`;
}

/**
 * Formats image path into full URL or returns existing absolute URL.
 * Handles undefined/null gracefully.
 */
export function getImageUrl(pathOrUrl?: string | null): string | undefined {
  if (!pathOrUrl || typeof pathOrUrl !== 'string') {
    return undefined;
  }

  // Already absolute URL
  if (pathOrUrl.startsWith('http://') || pathOrUrl.startsWith('https://')) {
    return pathOrUrl;
  }

  const cleanBase = getApiBaseUrl();
  const cleanPath = pathOrUrl.startsWith('/') ? pathOrUrl : `/${pathOrUrl}`;

  return `${cleanBase}${cleanPath}`;
}
