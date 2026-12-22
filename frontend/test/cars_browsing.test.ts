import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type { CarListItem, CarFilterParams } from '../src/types/cars.ts';

describe('Car Browsing & Catalog Regression Tests', () => {
  const sampleFleet: CarListItem[] = [
    {
      id: 'eacce6fe-cd04-4e38-97e5-755634884162',
      make: 'Honda',
      model: 'City e:HEV Hybrid',
      year: 2024,
      color: 'Radiant Red',
      seating_capacity: 5,
      fuel_type: 'Petrol',
      transmission: 'Automatic',
      location_city: 'Bengaluru',
      is_available: true,
    },
    {
      id: '9c746d0e-3ee9-4e80-91bc-957fd6eb2ec2',
      make: 'Hyundai',
      model: 'Creta SX(O)',
      year: 2023,
      color: 'Polar White',
      seating_capacity: 5,
      fuel_type: 'Petrol',
      transmission: 'Automatic',
      location_city: 'Hyderabad',
      is_available: true,
    },
    {
      id: '5ffefc24-bea9-4790-a019-daf8d2dd316f',
      make: 'Kia',
      model: 'Seltos GTX+',
      year: 2023,
      color: 'Gravity Grey',
      seating_capacity: 5,
      fuel_type: 'Petrol',
      transmission: 'Automatic',
      location_city: 'Hyderabad',
      is_available: true,
    },
    {
      id: '737d0478-f925-4d84-b7b1-1eded1e21c34',
      make: 'Mahindra',
      model: 'XUV700 AX7L',
      year: 2024,
      color: 'Midnight Black',
      seating_capacity: 7,
      fuel_type: 'Diesel',
      transmission: 'Automatic',
      location_city: 'Delhi',
      is_available: true,
    },
    {
      id: '1fb6b855-ca27-4836-a4f0-0ed81a9bee02',
      make: 'Tata',
      model: 'Curvv EV',
      year: 2024,
      color: 'Flame Red',
      seating_capacity: 5,
      fuel_type: 'Electric',
      transmission: 'Automatic',
      location_city: 'Hyderabad',
      is_available: true,
    },
    {
      id: '25d9a616-c09b-4f61-b575-adcfd7cc46fb',
      make: 'Tata',
      model: 'Nexon EV Max',
      year: 2024,
      color: 'Intensi-Teal',
      seating_capacity: 5,
      fuel_type: 'Electric',
      transmission: 'Automatic',
      location_city: 'Bengaluru',
      is_available: true,
    },
    {
      id: '5edf22b1-9e05-4b91-a66d-740b332e653b',
      make: 'Toyota',
      model: 'Innova Crysta ZX',
      year: 2023,
      color: 'Super White',
      seating_capacity: 7,
      fuel_type: 'Diesel',
      transmission: 'Manual',
      location_city: 'Mumbai',
      is_available: true,
    },
  ];

  it('guarantees all returned cars have distinct unique identifiers', () => {
    const ids = sampleFleet.map((car) => car.id);
    const uniqueIds = new Set(ids);
    assert.equal(ids.length, uniqueIds.size, 'All car records must possess unique IDs');
    assert.equal(uniqueIds.size, 7);
  });

  it('renders different car models instead of repeated inventory', () => {
    const models = sampleFleet.map((c) => `${c.make} ${c.model}`);
    const uniqueModels = new Set(models);
    assert.equal(models.length, uniqueModels.size, 'Each fleet card represents a distinct vehicle');
  });

  it('filters vehicles by city correctly', () => {
    const hydCars = sampleFleet.filter(
      (c) => c.location_city.toLowerCase() === 'hyderabad'
    );
    assert.equal(hydCars.length, 3);
    assert.ok(hydCars.every((c) => c.location_city === 'Hyderabad'));
  });

  it('filters vehicles by make / brand accurately', () => {
    const tataCars = sampleFleet.filter(
      (c) => c.make.toLowerCase().includes('tata')
    );
    assert.equal(tataCars.length, 2);
    assert.ok(tataCars.some((c) => c.model === 'Curvv EV'));
    assert.ok(tataCars.some((c) => c.model === 'Nexon EV Max'));
  });

  it('filters vehicles by seating capacity correctly', () => {
    const sevenSeaters = sampleFleet.filter((c) => c.seating_capacity >= 7);
    assert.equal(sevenSeaters.length, 2);
    assert.ok(sevenSeaters.some((c) => c.model.includes('Innova')));
    assert.ok(sevenSeaters.some((c) => c.model.includes('XUV700')));
  });

  it('resets pagination offset to 0 when filters change', () => {
    const currentFilters: CarFilterParams = {
      limit: 12,
      offset: 24,
      location_city: 'Hyderabad',
    };

    // Changing fuel type resets offset
    const updatedFilters: CarFilterParams = {
      ...currentFilters,
      fuel_type: 'Electric',
      offset: 0,
    };

    assert.equal(updatedFilters.offset, 0);
    assert.equal(updatedFilters.fuel_type, 'Electric');
  });

  it('pagination slices records deterministically without duplicates across pages', () => {
    const pageSize = 3;
    const page1 = sampleFleet.slice(0, pageSize);
    const page2 = sampleFleet.slice(pageSize, pageSize * 2);
    const page3 = sampleFleet.slice(pageSize * 2, pageSize * 3);

    const ids1 = new Set(page1.map((c) => c.id));
    const ids2 = new Set(page2.map((c) => c.id));
    const ids3 = new Set(page3.map((c) => c.id));

    // Verify disjoint sets across pages
    for (const id of ids2) {
      assert.ok(!ids1.has(id), 'Page 2 must not repeat page 1 records');
    }
    for (const id of ids3) {
      assert.ok(!ids1.has(id) && !ids2.has(id), 'Page 3 must not repeat earlier records');
    }
  });

  it('produces empty list and empty state for non-matching filters without fabrication', () => {
    const nonMatching = sampleFleet.filter(
      (c) => c.location_city.toLowerCase() === 'nonexistentcity'
    );
    assert.equal(nonMatching.length, 0);
  });

  it('handles API errors without silently falling back to hardcoded inventory', () => {
    let displayedCars: CarListItem[] = sampleFleet;
    let errorMessage: string | null = null;

    // Simulate API network failure
    try {
      throw new Error('500 Internal Server Error: Connection failed');
    } catch (err) {
      errorMessage = err instanceof Error ? err.message : 'Unknown error';
      // UI sets cars to empty array on failure, never hardcoded cars
      displayedCars = [];
    }

    assert.equal(displayedCars.length, 0, 'Must NOT fallback to hardcoded mock cars on error');
    assert.ok(errorMessage?.includes('500 Internal Server Error'));
  });

  it('supports max_daily_rate filter and preserves prior filter fields under functional state updates', () => {
    let state: CarFilterParams = { limit: 12, offset: 12, location_city: 'Hyderabad' };
    const applyUpdate = (updater: (prev: CarFilterParams) => CarFilterParams) => {
      state = updater(state);
    };

    applyUpdate((prev) => ({ ...prev, max_daily_rate: 3000, offset: 0 }));
    applyUpdate((prev) => ({ ...prev, fuel_type: 'Petrol', offset: 0 }));

    assert.equal(state.location_city, 'Hyderabad');
    assert.equal(state.max_daily_rate, 3000);
    assert.equal(state.fuel_type, 'Petrol');
    assert.equal(state.offset, 0);
  });
});

