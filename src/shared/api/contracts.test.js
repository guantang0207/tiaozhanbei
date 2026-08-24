import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  RequestCancelledError,
  getAlgorithmJob,
  getCourses,
  waitForAlgorithmJob,
} from './client';
import { getTaskHint } from '../../features/practice/api';

function response(data, { status = 200, code = 0, message = 'success' } = {}) {
  return new Response(JSON.stringify({ code, message, data, requestId: 'req-test' }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('API request contracts', () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });

  it('treats caller cancellation as internal control flow instead of timeout 1011', async () => {
    vi.stubGlobal('fetch', vi.fn((_url, options) => new Promise((_resolve, reject) => {
      options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    })));
    const controller = new AbortController();
    const pending = getCourses({ signal: controller.signal });
    controller.abort();
    await expect(pending).rejects.toBeInstanceOf(RequestCancelledError);
  });

  it('rejects a successful envelope with malformed business fields as 1012', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response([{ id: 'course-without-name' }])));
    await expect(getCourses()).rejects.toMatchObject({ code: 1012 });
  });

  it('uses the backend structured failure code from a failed job', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({
      id: 'job-1',
      kind: 'practice_planning',
      status: 'failed',
      stage: 'failed',
      progress: 100,
      attempts: 3,
      error: '课程尚未准备好',
      errorCode: 3010,
    })));
    await expect(waitForAlgorithmJob('job-1')).rejects.toEqual(expect.objectContaining({
      code: 3010,
      message: '课程尚未准备好',
    }));
  });

  it('polls a pending job until the backend reports completion', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(response({
        id: 'job-2',
        kind: 'knowledge_extraction',
        status: 'pending',
        stage: 'queued',
        progress: 0,
        attempts: 0,
      }))
      .mockResolvedValueOnce(response({
        id: 'job-2',
        kind: 'knowledge_extraction',
        status: 'completed',
        stage: 'persisted',
        progress: 100,
        attempts: 1,
      }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(waitForAlgorithmJob('job-2', {
      intervalMs: 1,
      timeoutMs: 100,
    })).resolves.toMatchObject({ status: 'completed', progress: 100 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('accepts a completed job with validated partial-generation metadata', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({
      id: 'job-partial',
      kind: 'variant_generation',
      status: 'completed',
      stage: 'persisted',
      progress: 100,
      attempts: 1,
      result: {
        requestedCount: 3,
        generatedCount: 1,
        warnings: ['仅生成 1 道通过校验的变式题'],
      },
    })));

    await expect(getAlgorithmJob('job-partial')).resolves.toMatchObject({
      result: {
        requestedCount: 3,
        generatedCount: 1,
        warnings: ['仅生成 1 道通过校验的变式题'],
      },
    });
  });

  it.each([
    [{ requestedCount: '3', generatedCount: 1, warnings: [] }, 'requestedCount'],
    [{ requestedCount: 3, generatedCount: null, warnings: [] }, 'generatedCount'],
    [{ requestedCount: 3, generatedCount: 1, warnings: '不足数量' }, 'warnings array'],
    [{ requestedCount: 3, generatedCount: 1, warnings: [7007] }, 'warning string'],
  ])('rejects malformed job result metadata (%s: %s)', async (result) => {
    vi.stubGlobal('fetch', vi.fn(async () => response({
      id: 'job-malformed',
      kind: 'variant_generation',
      status: 'completed',
      stage: 'persisted',
      progress: 100,
      attempts: 1,
      result,
    })));

    await expect(getAlgorithmJob('job-malformed')).rejects.toMatchObject({ code: 1012 });
  });

  it.each([undefined, null])('keeps legacy jobs with result %s compatible', async (result) => {
    const job = {
      id: 'job-legacy',
      kind: 'knowledge_extraction',
      status: 'completed',
      stage: 'persisted',
      progress: 100,
      attempts: 1,
    };
    if (result === null) job.result = null;
    vi.stubGlobal('fetch', vi.fn(async () => response(job)));

    await expect(getAlgorithmJob('job-legacy')).resolves.toMatchObject({ id: 'job-legacy' });
  });

  it('keeps non-variant job result payloads compatible', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({
      id: 'job-knowledge',
      kind: 'knowledge_extraction',
      status: 'completed',
      stage: 'persisted',
      progress: 100,
      attempts: 1,
      result: {
        schemaVersion: '1.0',
        chunkCount: 4,
        knowledgePointCount: 2,
        warnings: [],
      },
    })));

    await expect(getAlgorithmJob('job-knowledge')).resolves.toMatchObject({
      result: { chunkCount: 4 },
    });
  });

  it('cancels polling while a job is pending without surfacing a timeout', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({
      id: 'job-3',
      kind: 'practice_planning',
      status: 'pending',
      stage: 'queued',
      progress: 0,
      attempts: 0,
    })));
    const controller = new AbortController();
    const pending = waitForAlgorithmJob('job-3', {
      signal: controller.signal,
      intervalMs: 50,
      onProgress: () => controller.abort(),
    });
    await expect(pending).rejects.toBeInstanceOf(RequestCancelledError);
  });

  it('keeps a non-zero backend response as ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => response({}, {
      status: 409,
      code: 7008,
      message: '任务已存在',
    })));
    await expect(getCourses()).rejects.toBeInstanceOf(ApiError);
  });

  it('gets a task hint through the scoped question endpoint', async () => {
    expect(getTaskHint).toEqual(expect.any(Function));
    const fetchMock = vi.fn(async () => response({ hint: '回忆定义再作答' }));
    vi.stubGlobal('fetch', fetchMock);

    await expect(getTaskHint('course 1', 'task/1', 'question?1')).resolves.toEqual({
      hint: '回忆定义再作答',
    });
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/courses/course%201/tasks/task%2F1/hint?questionId=question%3F1',
      expect.objectContaining({ credentials: 'include' }),
    );
  });
});
