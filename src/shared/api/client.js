import { ApiError, RequestCancelledError } from './errors';

const API_BASE = (import.meta.env.VITE_API_BASE || '/api').replace(/\/$/, '');
const DEFAULT_TIMEOUT_MS = Number(import.meta.env.VITE_API_TIMEOUT_MS) || 15000;
const CSRF_COOKIE_NAME = import.meta.env.VITE_CSRF_COOKIE_NAME || 'zhixue_csrf';
const JOB_POLL_INTERVAL_MS = 1500;
const JOB_POLL_TIMEOUT_MS = 5 * 60 * 1000;
const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

export const AUTH_REQUIRED_EVENT = 'zhixue:auth-required';

export { ApiError, RequestCancelledError, isRequestCancelled } from './errors';
function cancelledRequestError(cause) {
  return new RequestCancelledError(cause);
}

function wait(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(cancelledRequestError());
      return;
    }

    let timer;
    const handleAbort = () => {
      clearTimeout(timer);
      reject(cancelledRequestError());
    };
    timer = setTimeout(() => {
      signal?.removeEventListener('abort', handleAbort);
      resolve();
    }, ms);
    signal?.addEventListener('abort', handleAbort, { once: true });
  });
}

function encodePath(value) {
  return encodeURIComponent(String(value));
}

function idempotencyHeaders(key) {
  return key ? { 'Idempotency-Key': key } : undefined;
}

function getCookie(name) {
  const prefix = `${encodeURIComponent(name)}=`;
  const entry = document.cookie
    .split(';')
    .map(part => part.trim())
    .find(part => part.startsWith(prefix));
  if (!entry) return '';
  try {
    return decodeURIComponent(entry.slice(prefix.length));
  } catch {
    return entry.slice(prefix.length);
  }
}

function contractError(name, value) {
  throw new ApiError({
    message: `${name}响应字段不符合接口契约`,
    code: 1012,
    details: value,
  });
}

function objectValue(name, value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) contractError(name, value);
  return value;
}

function stringField(name, value, field) {
  if (typeof value[field] !== 'string' || !value[field]) contractError(name, value);
}

function numberField(name, value, field) {
  if (!Number.isFinite(value[field])) contractError(name, value);
}

function arrayValue(name, value) {
  if (!Array.isArray(value)) contractError(name, value);
  return value;
}

const schemas = {
  course(value) {
    const item = objectValue('课程', value);
    stringField('课程', item, 'id');
    stringField('课程', item, 'name');
    stringField('课程', item, 'time');
    numberField('课程', item, 'progress');
    numberField('课程', item, 'chapters');
    return item;
  },
  courses(value) {
    return arrayValue('课程列表', value).map(schemas.course);
  },
  courseDetail(value) {
    const item = objectValue('课程详情', value);
    stringField('课程详情', item, 'id');
    stringField('课程详情', item, 'name');
    stringField('课程详情', item, 'totalTime');
    numberField('课程详情', item, 'todayTasks');
    numberField('课程详情', item, 'mastery');
    if (!Array.isArray(item.tasks)) contractError('课程详情', value);
    return item;
  },
  job(value) {
    if (value === null) return value;
    const item = objectValue('算法任务', value);
    for (const field of ['id', 'kind', 'status', 'stage']) stringField('算法任务', item, field);
    numberField('算法任务', item, 'progress');
    numberField('算法任务', item, 'attempts');
    if (item.errorCode !== null && item.errorCode !== undefined && !Number.isFinite(item.errorCode)) {
      contractError('算法任务', value);
    }
    if (item.retryAt !== null && item.retryAt !== undefined && typeof item.retryAt !== 'string') {
      contractError('算法任务', value);
    }
    if (item.kind === 'variant_generation' && item.result !== null && item.result !== undefined) {
      const result = objectValue('算法任务结果', item.result);
      numberField('算法任务结果', result, 'requestedCount');
      numberField('算法任务结果', result, 'generatedCount');
      const warnings = arrayValue('算法任务结果警告', result.warnings);
      if (warnings.some(warning => typeof warning !== 'string')) {
        contractError('算法任务结果', value);
      }
    }
    return item;
  },
  uploads(value) {
    return arrayValue('上传', value).map(item => {
      const upload = objectValue('上传', item);
      for (const field of ['id', 'name', 'sha256', 'status', 'jobId']) {
        stringField('上传', upload, field);
      }
      numberField('上传', upload, 'size');
      return upload;
    });
  },
  questions(value) {
    return arrayValue('题目列表', value).map(item => {
      const question = objectValue('题目', item);
      for (const field of ['id', 'question', 'type']) stringField('题目', question, field);
      if (question.options !== undefined && !Array.isArray(question.options)) {
        contractError('题目', item);
      }
      if (!Array.isArray(question.knowledgePoints)) contractError('题目', item);
      if (question.completed !== undefined && typeof question.completed !== 'boolean') {
        contractError('题目', item);
      }
      return question;
    });
  },
  taskHint(value) {
    if (typeof value === 'string' && value) return value;
    const item = objectValue('题目提示', value);
    stringField('题目提示', item, 'hint');
    return item;
  },
  plan(value) {
    const item = objectValue('学习规划', value);
    stringField('学习规划', item, 'courseName');
    numberField('学习规划', item, 'mastery');
    if (!Array.isArray(item.stages)) contractError('学习规划', value);
    item.stages.forEach(stageValue => {
      const stage = objectValue('学习阶段', stageValue);
      for (const field of ['week', 'title', 'duration']) stringField('学习阶段', stage, field);
      numberField('学习阶段', stage, 'questions');
      if (!Array.isArray(stage.points)) contractError('学习阶段', stageValue);
    });
    return item;
  },
  wrongPage(value) {
    const item = objectValue('错题列表', value);
    for (const field of ['page', 'pageSize', 'total', 'reviewedCount']) {
      numberField('错题列表', item, field);
    }
    arrayValue('错题列表项', item.items).forEach(rowValue => {
      const row = objectValue('错题列表项', rowValue);
      for (const field of ['id', 'questionId', 'topic', 'date', 'courseId']) {
        stringField('错题列表项', row, field);
      }
    });
    return item;
  },
  wrongDetail(value) {
    const item = objectValue('错题详情', value);
    for (const field of ['id', 'questionId', 'question', 'type', 'courseId']) {
      stringField('错题详情', item, field);
    }
    if (!Array.isArray(item.knowledgePoints)) contractError('错题详情', value);
    return item;
  },
  graph(value) {
    const item = objectValue('知识图谱', value);
    if (!Array.isArray(item.nodes) || !Array.isArray(item.edges)) contractError('知识图谱', value);
    item.nodes.forEach(nodeValue => {
      const node = objectValue('知识图谱节点', nodeValue);
      for (const field of ['id', 'label', 'type']) stringField('知识图谱节点', node, field);
      numberField('知识图谱节点', node, 'x');
      numberField('知识图谱节点', node, 'y');
    });
    item.edges.forEach(edgeValue => {
      const edge = objectValue('知识图谱边', edgeValue);
      stringField('知识图谱边', edge, 'from');
      stringField('知识图谱边', edge, 'to');
    });
    return item;
  },
  profile(value) {
    const item = objectValue('用户资料', value);
    stringField('用户资料', item, 'name');
    return item;
  },
  stats(value) {
    const item = objectValue('用户统计', value);
    if (!Number.isFinite(item.totalQuestions) || !Number.isFinite(item.courses)) {
      contractError('用户统计', value);
    }
    return item;
  },
};

async function parseResponseBody(response) {
  if (response.status === 204) return undefined;
  const text = await response.text();
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch (cause) {
    throw new ApiError({
      message: response.ok ? '服务响应格式错误' : '后端服务暂不可用',
      code: response.ok ? 1012 : 1009,
      httpStatus: response.status,
      requestId: response.headers.get('x-request-id') || '',
      details: { responseText: text.slice(0, 500) },
      cause,
    });
  }
}

export async function request(path, options = {}) {
  const {
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers: customHeaders = {},
    signal: externalSignal,
    validate,
    ...fetchOptions
  } = options;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const bodyIsFormData = typeof FormData !== 'undefined' && fetchOptions.body instanceof FormData;
  const headers = new Headers(customHeaders);
  const method = (fetchOptions.method || 'GET').toUpperCase();
  const forwardAbort = () => controller.abort();

  if (!bodyIsFormData && fetchOptions.body != null && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (UNSAFE_METHODS.has(method) && !headers.has('X-CSRF-Token')) {
    const csrfToken = getCookie(CSRF_COOKIE_NAME);
    if (csrfToken) headers.set('X-CSRF-Token', csrfToken);
  }

  if (externalSignal) {
    if (externalSignal.aborted) controller.abort();
    else externalSignal.addEventListener('abort', forwardAbort, { once: true });
  }

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      credentials: 'include',
      ...fetchOptions,
      headers,
      signal: controller.signal,
    });
    const payload = await parseResponseBody(response);
    const requestId = payload?.requestId || response.headers.get('x-request-id') || '';

    if (response.status === 204 && response.ok) return { success: true };

    if (!payload || typeof payload !== 'object' || typeof payload.code !== 'number') {
      throw new ApiError({
        message: response.ok ? '服务响应不符合统一接口契约' : '后端服务暂不可用',
        code: response.ok ? 1012 : 1009,
        httpStatus: response.status,
        requestId,
        details: payload,
      });
    }

    if (!response.ok || payload.code !== 0) {
      const sessionInvalid = (
        response.status === 401 && [2002, 2003, 2004].includes(payload.code)
      ) || payload.code === 2006;
      if (sessionInvalid) {
        window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT, { detail: payload }));
      }
      throw new ApiError({
        message: payload.message || `请求失败（HTTP ${response.status}）`,
        code: payload.code || response.status,
        httpStatus: response.status,
        requestId,
        details: payload.data,
      });
    }

    return validate ? validate(payload.data) : payload.data;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof RequestCancelledError) throw error;
    if (error?.name === 'AbortError') {
      if (externalSignal?.aborted) throw cancelledRequestError(error);
      if (timedOut) {
        throw new ApiError({ message: '请求超时，请稍后重试', code: 1011, cause: error });
      }
      throw cancelledRequestError(error);
    }
    throw new ApiError({ message: '无法连接服务器，请检查网络或后端服务', code: 1009, cause: error });
  } finally {
    clearTimeout(timer);
    externalSignal?.removeEventListener('abort', forwardAbort);
  }
}

export function getErrorMessage(error) {
  if (!error) return '请求失败，请稍后重试';
  const suffix = error.requestId ? `（请求编号：${error.requestId}）` : '';
  return `${error.message || '请求失败，请稍后重试'}${suffix}`;
}

export const register = data => request('/auth/register', {
  method: 'POST',
  body: JSON.stringify(data),
});
export const login = data => request('/auth/login', {
  method: 'POST',
  body: JSON.stringify(data),
});
export const getAuthSession = ({ signal } = {}) => request('/auth/session', { signal });

export const getCourses = ({ signal } = {}) => request('/courses', { signal, validate: schemas.courses });
export const getCourseDetail = (id, { signal } = {}) => request(`/courses/${encodePath(id)}`, {
  signal,
  validate: schemas.courseDetail,
});
export const createCourse = (data, { signal, idempotencyKey } = {}) => request('/courses', {
  method: 'POST',
  body: JSON.stringify(data),
  headers: idempotencyHeaders(idempotencyKey),
  signal,
  validate: schemas.course,
});
export const uploadCourseFiles = (courseId, files, { signal, idempotencyKey } = {}) => {
  const formData = new FormData();
  files.forEach(file => formData.append('files', file));
  return request(`/courses/${encodePath(courseId)}/files`, {
    method: 'POST',
    body: formData,
    headers: idempotencyHeaders(idempotencyKey),
    timeoutMs: 120000,
    signal,
    validate: schemas.uploads,
  });
};
export const getAlgorithmJob = (jobId, { signal } = {}) =>
  request(`/algorithm-jobs/${encodePath(jobId)}`, { signal, validate: schemas.job });
export const enqueueKnowledgeExtraction = (
  courseId,
  materialIds,
  { signal, idempotencyKey } = {},
) =>
  request('/algorithms/knowledge-extraction/jobs', {
    method: 'POST',
    body: JSON.stringify({ courseId, payload: { materialIds } }),
    headers: idempotencyHeaders(idempotencyKey),
    signal,
    validate: schemas.job,
  });
export const getLatestCourseJob = (courseId, kind, { signal } = {}) => {
  const params = new URLSearchParams({ kind });
  return request(`/courses/${encodePath(courseId)}/algorithm-jobs/latest?${params}`, {
    signal,
    validate: schemas.job,
  });
};

export async function waitForAlgorithmJob(jobId, {
  signal,
  intervalMs = JOB_POLL_INTERVAL_MS,
  timeoutMs = JOB_POLL_TIMEOUT_MS,
  onProgress,
} = {}) {
  if (!jobId) {
    throw new ApiError({ message: '任务响应缺少任务 ID', code: 1012 });
  }

  const startedAt = Date.now();
  while (Date.now() - startedAt < timeoutMs) {
    if (signal?.aborted) throw cancelledRequestError();

    const job = await getAlgorithmJob(jobId, { signal });
    if (!job || !['pending', 'running', 'completed', 'failed'].includes(job.status)) {
      throw new ApiError({
        message: '任务状态响应不符合接口契约',
        code: 1012,
        details: job,
      });
    }
    onProgress?.(job);

    if (job.status === 'completed') return job;
    if (job.status === 'failed') {
      const failureCode = job.errorCode || (job.kind === 'knowledge_extraction'
        ? 4008
        : job.kind === 'variant_generation'
          ? 6008
          : 7010);
      throw new ApiError({
        message: job.error || '任务处理失败，请重试',
        code: failureCode,
        details: { job },
      });
    }

    const remainingMs = timeoutMs - (Date.now() - startedAt);
    if (remainingMs > 0) await wait(Math.min(intervalMs, remainingMs), signal);
  }

  throw new ApiError({
    message: '任务处理超时，可稍后重新查询或重试',
    code: 7003,
    details: { jobId },
  });
}
export const getCoursePlan = (courseId, { signal } = {}) => request(
  `/courses/${encodePath(courseId)}/plan`,
  { signal, validate: schemas.plan },
);

export const reportStudyTime = (courseId, seconds, clientAttemptId) => request('/study-time', {
  method: 'POST',
  body: JSON.stringify({ courseId, seconds, clientAttemptId }),
  timeoutMs: 5000,
  keepalive: true,
});

export const getWrongAnswers = (courseId, { page = 1, pageSize = 100, signal } = {}) => {
  const params = new URLSearchParams({ page: String(page), pageSize: String(pageSize) });
  if (courseId) params.set('courseId', String(courseId));
  return request(`/wrong-answers?${params}`, { signal, validate: schemas.wrongPage });
};
export const getWrongAnswerDetail = (id, { signal } = {}) => request(
  `/wrong-answers/${encodePath(id)}`,
  { signal, validate: schemas.wrongDetail },
);
export const redoWrongAnswer = (id, payload, { signal } = {}) => request(`/wrong-answers/${encodePath(id)}/redo`, {
  method: 'POST',
  body: JSON.stringify(payload),
  signal,
});
export const getWrongAnswerHint = (id, { signal } = {}) => request(
  `/wrong-answers/${encodePath(id)}/hint`,
  { signal },
);

export const getVariantQuestions = (questionId, { signal } = {}) => request(
  `/questions/${encodePath(questionId)}/variants`,
  { signal, validate: schemas.questions },
);
export const submitVariantAnswer = (variantId, payload, { signal } = {}) => request(`/variants/${encodePath(variantId)}/submit`, {
  method: 'POST',
  body: JSON.stringify(payload),
  signal,
});

export const getKnowledgeGraph = (courseId, { signal } = {}) =>
  request(`/courses/${encodePath(courseId)}/knowledge-graph`, { signal, validate: schemas.graph });
export const getUserProfile = ({ signal } = {}) => request('/user/profile', {
  signal,
  validate: schemas.profile,
});
export const getUserStats = ({ signal } = {}) => request('/user/stats', {
  signal,
  validate: schemas.stats,
});
export const logout = () => request('/auth/logout', { method: 'POST' });

export const generateVariants = (questionId, { idempotencyKey, signal } = {}) =>
  request(`/llm/variants/${encodePath(questionId)}`, {
    method: 'POST',
    headers: idempotencyHeaders(idempotencyKey),
    timeoutMs: 120000,
    signal,
    validate: schemas.job,
  });
export const llmGeneratePlan = (courseId, { signal, idempotencyKey } = {}) =>
  request(`/llm/plan/${encodePath(courseId)}`, {
    method: 'POST',
    headers: idempotencyHeaders(idempotencyKey),
    timeoutMs: 120000,
    signal,
    validate: schemas.job,
  });
