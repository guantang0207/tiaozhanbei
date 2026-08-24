import { afterEach, describe, expect, it, vi } from 'vitest';

import { request } from './client';
import { ApiError } from './errors';


describe('shared request client', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('returns data from a successful API envelope', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 0,
      message: 'success',
      data: { id: 'course-1' },
      requestId: 'req-success',
    }), { status: 200 })));

    await expect(request('/courses')).resolves.toEqual({ id: 'course-1' });
  });

  it('throws a structured ApiError and never returns null on failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 3001,
      message: '课程不存在',
      data: { courseId: 'missing' },
      requestId: 'req-failure',
    }), { status: 404 })));

    await expect(request('/courses/missing')).rejects.toEqual(expect.objectContaining({
      name: 'ApiError',
      code: 3001,
      status: 404,
      requestId: 'req-failure',
    }));
  });

  it('normalizes network failures as ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));

    await expect(request('/courses')).rejects.toBeInstanceOf(ApiError);
  });
});
