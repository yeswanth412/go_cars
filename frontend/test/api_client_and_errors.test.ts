import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

// Helper simulating response interceptor formatting logic
function formatBackendError(errorResponse: {
  status?: number;
  data?: {
    message?: string;
    detail?: string | Array<{ loc?: string[]; msg?: string }>;
    details?: Array<{ loc?: string[]; msg?: string }>;
    error_code?: string;
  };
  message?: string;
}) {
  let errorMsg =
    errorResponse.data?.message ||
    (typeof errorResponse.data?.detail === 'string' ? errorResponse.data?.detail : '') ||
    '';

  if (!errorMsg && Array.isArray(errorResponse.data?.details)) {
    errorMsg = errorResponse.data.details
      .map((d) => `${d.loc ? d.loc.filter((l) => l !== 'body').join('.') + ': ' : ''}${d.msg}`)
      .join('; ');
  } else if (!errorMsg && Array.isArray(errorResponse.data?.detail)) {
    errorMsg = errorResponse.data.detail
      .map((d) => `${d.loc ? d.loc.filter((l) => l !== 'body').join('.') + ': ' : ''}${d.msg}`)
      .join('; ');
  }

  if (!errorMsg) {
    errorMsg = errorResponse.message || 'An unexpected network error occurred';
  }

  return {
    message: errorMsg,
    status: errorResponse.status,
    errorCode: errorResponse.data?.error_code,
    details: errorResponse.data?.details || errorResponse.data?.detail,
  };
}

describe('API Client Error Interception & Formatting', () => {
  it('formats standard string detail messages', () => {
    const error = formatBackendError({
      status: 400,
      data: { detail: 'Active booking already exists' },
    });
    assert.equal(error.message, 'Active booking already exists');
    assert.equal(error.status, 400);
  });

  it('formats FastAPI 422 validation error arrays cleanly', () => {
    const error = formatBackendError({
      status: 422,
      data: {
        detail: [
          { loc: ['body', 'start_time'], msg: 'start_time must be in the future' },
          { loc: ['body', 'end_time'], msg: 'end_time is required' },
        ],
      },
    });
    assert.equal(
      error.message,
      'start_time: start_time must be in the future; end_time: end_time is required'
    );
    assert.equal(error.status, 422);
  });

  it('preserves structured error code when available', () => {
    const error = formatBackendError({
      status: 409,
      data: {
        message: 'Vehicle is currently unavailable for the chosen schedule',
        error_code: 'VEHICLE_OVERLAPPING_SCHEDULE',
      },
    });
    assert.equal(error.message, 'Vehicle is currently unavailable for the chosen schedule');
    assert.equal(error.errorCode, 'VEHICLE_OVERLAPPING_SCHEDULE');
    assert.equal(error.status, 409);
  });

  it('identifies 401 unauthenticated session expiry', () => {
    const error = formatBackendError({
      status: 401,
      data: { detail: 'Token has expired' },
    });
    assert.equal(error.status, 401);
    assert.equal(error.message, 'Token has expired');
  });

  it('falls back to network error message when response body is absent', () => {
    const error = formatBackendError({
      message: 'Network Error: connection refused',
    });
    assert.equal(error.message, 'Network Error: connection refused');
    assert.equal(error.status, undefined);
  });
});
