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

  // In development, if Vite proxy is configured, relative path '/api/...' works.
  // Using explicit API_BASE_URL guarantees compatibility in all environments.
  const globalProc = typeof globalThis !== 'undefined' ? (globalThis as Record<string, any>).process : undefined;
  const envBase =
    (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_API_BASE_URL) ||
    (globalProc && globalProc.env && globalProc.env.VITE_API_BASE_URL);
  const baseUrl = envBase || 'http://localhost:8000';
  const cleanBase = baseUrl.replace(/\/+$/, '');
  const cleanPath = pathOrUrl.startsWith('/') ? pathOrUrl : `/${pathOrUrl}`;

  return `${cleanBase}${cleanPath}`;
}
