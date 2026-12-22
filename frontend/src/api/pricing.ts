import apiClient from './client';
import type {
  PricingAddonCatalogItem,
  PricingQuoteRequest,
  PricingQuoteResponse,
} from '../types/pricing';

/**
 * Fetch platform-authoritative optional trip add-ons catalog.
 */
export async function getPricingAddons(): Promise<PricingAddonCatalogItem[]> {
  const response = await apiClient.get<PricingAddonCatalogItem[]>('/api/v1/pricing/addons');
  return response.data;
}

/**
 * Request a public read-only server pricing estimate (usable before sign-in).
 */
export async function estimatePricingQuote(
  request: PricingQuoteRequest
): Promise<PricingQuoteResponse> {
  const response = await apiClient.post<PricingQuoteResponse>('/api/v1/pricing/estimate', request);
  return response.data;
}

/**
 * Request an authoritative server-side pricing quote for an authenticated user.
 */
export async function getPricingQuote(request: PricingQuoteRequest): Promise<PricingQuoteResponse> {
  const response = await apiClient.post<PricingQuoteResponse>('/api/v1/pricing/quote', request);
  return response.data;
}