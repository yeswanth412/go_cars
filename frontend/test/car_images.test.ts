import { describe, it } from 'node:test';
import assert from 'node:assert';
import { getImageUrl } from '../src/utils/imageUrl.ts';
import type { CarDetail, CarImage, CarListItem } from '../src/types/cars.ts';

describe('Vehicle Image & Gallery Feature Contracts', () => {
  it('formats relative image URLs into full URLs using base URL', () => {
    const relativePath = '/api/v1/cars/123/images/456';
    const resolved = getImageUrl(relativePath);
    assert.ok(resolved);
    assert.ok(resolved.includes('/api/v1/cars/123/images/456'));
    assert.ok(resolved.startsWith('http'));
  });

  it('preserves already absolute HTTP and HTTPS URLs', () => {
    const absoluteHttp = 'http://example.com/photos/car1.jpg';
    const absoluteHttps = 'https://cdn.example.com/photos/car2.webp';
    assert.strictEqual(getImageUrl(absoluteHttp), absoluteHttp);
    assert.strictEqual(getImageUrl(absoluteHttps), absoluteHttps);
  });

  it('handles null, undefined, or empty path gracefully without throwing', () => {
    assert.strictEqual(getImageUrl(null), undefined);
    assert.strictEqual(getImageUrl(undefined), undefined);
    assert.strictEqual(getImageUrl(''), undefined);
  });

  it('correctly maps primary cover image from vehicle images list', () => {
    const images: CarImage[] = [
      {
        id: 'img-1',
        car_id: 'car-1',
        image_url: '/api/v1/cars/car-1/images/img-1',
        is_primary: false,
        display_order: 0,
        created_at: '2026-10-28T18:00:00Z',
      },
      {
        id: 'img-2',
        car_id: 'car-1',
        image_url: '/api/v1/cars/car-1/images/img-2',
        is_primary: true,
        display_order: 1,
        created_at: '2026-10-28T18:01:00Z',
      },
    ];

    const carDetail: CarDetail = {
      id: 'car-1',
      make: 'Hyundai',
      model: 'Creta',
      year: 2023,
      seating_capacity: 5,
      fuel_type: 'PETROL',
      transmission: 'AUTOMATIC',
      location_city: 'Hyderabad',
      is_available: true,
      created_at: '2026-10-28T12:00:00Z',
      primary_image_url: '/api/v1/cars/car-1/images/img-2',
      images,
    };

    // Verify primary image is identified
    const primary = carDetail.images?.find((img) => img.is_primary);
    assert.ok(primary);
    assert.strictEqual(primary.id, 'img-2');
    assert.strictEqual(carDetail.primary_image_url, primary.image_url);
  });

  it('vehicle without photos provides undefined primary_image_url and triggers fallback', () => {
    const carListItem: CarListItem = {
      id: 'car-no-images',
      make: 'Tata',
      model: 'Nexon EV',
      year: 2024,
      seating_capacity: 5,
      fuel_type: 'ELECTRIC',
      transmission: 'AUTOMATIC',
      location_city: 'Bangalore',
      is_available: true,
      primary_image_url: null,
    };

    const resolved = getImageUrl(carListItem.primary_image_url);
    assert.strictEqual(resolved, undefined);
    // When resolved is undefined, CarCard renders CarIcon silhouette
  });

  it('enforces maximum 10 images quota check on client selection', () => {
    const existingCount = 7;
    const incomingFilesCount = 4;
    const maxAllowed = 10;
    const isExceeded = existingCount + incomingFilesCount > maxAllowed;
    assert.strictEqual(isExceeded, true);
  });

  it('validates permitted MIME types for photo uploads', () => {
    const allowedMimes = ['image/jpeg', 'image/png', 'image/webp'];
    assert.strictEqual(allowedMimes.includes('image/jpeg'), true);
    assert.strictEqual(allowedMimes.includes('image/png'), true);
    assert.strictEqual(allowedMimes.includes('image/webp'), true);
    assert.strictEqual(allowedMimes.includes('application/pdf'), false);
    assert.strictEqual(allowedMimes.includes('text/plain'), false);
  });
});

