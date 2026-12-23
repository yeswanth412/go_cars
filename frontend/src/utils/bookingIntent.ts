import type { BookingType } from '../types/pricing';

export type CustomerPurpose = BookingType; // 'SELF_DRIVE' | 'WITH_DRIVER' | 'DRIVER_ONLY'

export interface BookingIntent {
  purpose: CustomerPurpose;
  pickupCity: string;
  startTime: string;
  endTime: string;
  ownVehicleDetails: string;
}

export interface PurposeOptionMeta {
  id: CustomerPurpose;
  label: string;
  shortTag: string;
  description: string;
  targetRoute: string;
  fieldLabels: [string, string, string];
}

export const PURPOSE_OPTIONS: readonly PurposeOptionMeta[] = [
  {
    id: 'SELF_DRIVE',
    label: 'Car Rentals',
    shortTag: 'SELF_DRIVE',
    description: 'Rent a verified vehicle and drive yourself with transparent pricing.',
    targetRoute: '/cars',
    fieldLabels: ['Pickup City / Location', 'Pickup Date & Time', 'Return Date & Time'],
  },
  {
    id: 'WITH_DRIVER',
    label: 'Car with Driver',
    shortTag: 'WITH_DRIVER',
    description: 'Book a curated vehicle together with a background-verified chauffeur.',
    targetRoute: '/cars',
    fieldLabels: ['Pickup City / Location', 'Trip Start Date & Time', 'Return Date & Time'],
  },
  {
    id: 'DRIVER_ONLY',
    label: 'Only Driver',
    shortTag: 'DRIVER_ONLY',
    description: 'Hire a verified professional driver for your own personal vehicle.',
    targetRoute: '/drivers',
    fieldLabels: [
      'Pickup City / Service Area',
      'Your Vehicle (Make, Model & Transmission)',
      'Chauffeur Pickup Date & Time',
    ],
  },
] as const;

const STORAGE_KEY = 'gocars_booking_intent';

export function getPurposeMeta(purpose: CustomerPurpose): PurposeOptionMeta {
  return PURPOSE_OPTIONS.find((item) => item.id === purpose) || PURPOSE_OPTIONS[0];
}

export function isValidCustomerPurpose(value: string | null | undefined): value is CustomerPurpose {
  return value === 'SELF_DRIVE' || value === 'WITH_DRIVER' || value === 'DRIVER_ONLY';
}

export function formatDateTimeLocal(date: Date): string {
  const pad = (n: number) => n.toString().padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function getMinDateTimeLocal(nowMs: number = Date.now()): string {
  return formatDateTimeLocal(new Date(nowMs));
}

export function isLocalDateTimeInPast(dateTimeLocal: string, nowMs: number = Date.now()): boolean {
  if (!dateTimeLocal || !dateTimeLocal.trim()) return true;
  const parsed = new Date(dateTimeLocal);
  if (isNaN(parsed.getTime())) return true;
  const currentMinuteFloorMs = Math.floor(nowMs / 60_000) * 60_000;
  return parsed.getTime() < currentMinuteFloorMs;
}

export function getDefaultDateTimeLocal(daysAhead: number, hours = 10): string {
  const d = new Date();
  d.setDate(d.getDate() + daysAhead);
  d.setHours(hours, 0, 0, 0);
  return formatDateTimeLocal(d);
}

export function createDefaultBookingIntent(purpose: CustomerPurpose = 'SELF_DRIVE'): BookingIntent {
  return {
    purpose,
    pickupCity: '',
    startTime: getDefaultDateTimeLocal(1, 10),
    endTime: getDefaultDateTimeLocal(2, 10),
    ownVehicleDetails: '',
  };
}

export function saveBookingIntent(intent: BookingIntent): void {
  if (typeof window === 'undefined' || typeof window.sessionStorage === 'undefined') return;
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(intent));
  } catch {
    // Ignore storage quota / privacy mode errors cleanly
  }
}

export function loadBookingIntent(): BookingIntent | null {
  if (typeof window === 'undefined' || typeof window.sessionStorage === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<BookingIntent>;
    if (!isValidCustomerPurpose(parsed.purpose)) return null;
    const parsedStart =
      typeof parsed.startTime === 'string' && !isLocalDateTimeInPast(parsed.startTime)
        ? parsed.startTime
        : getDefaultDateTimeLocal(1, 10);
    const parsedEnd =
      typeof parsed.endTime === 'string' &&
      !isLocalDateTimeInPast(parsed.endTime) &&
      new Date(parsed.endTime).getTime() > new Date(parsedStart).getTime()
        ? parsed.endTime
        : getDefaultDateTimeLocal(2, 10);
    return {
      purpose: parsed.purpose,
      pickupCity: typeof parsed.pickupCity === 'string' ? parsed.pickupCity : '',
      startTime: parsedStart,
      endTime: parsedEnd,
      ownVehicleDetails: typeof parsed.ownVehicleDetails === 'string' ? parsed.ownVehicleDetails : '',
    };
  } catch {
    return null;
  }
}

export function buildPurposeDestination(intent: BookingIntent): string {
  const params = new URLSearchParams();
  params.set('bookingType', intent.purpose);
  if (intent.pickupCity.trim()) {
    params.set('city', intent.pickupCity.trim());
  }
  if (intent.startTime.trim()) {
    params.set('startTime', intent.startTime.trim());
  }
  if (intent.purpose === 'DRIVER_ONLY') {
    if (intent.ownVehicleDetails.trim()) {
      params.set('vehicle', intent.ownVehicleDetails.trim());
    }
    return `/drivers?${params.toString()}`;
  }
  if (intent.endTime.trim()) {
    params.set('endTime', intent.endTime.trim());
  }
  return `/cars?${params.toString()}`;
}
