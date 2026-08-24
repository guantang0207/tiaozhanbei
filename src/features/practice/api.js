import { ApiError, request } from '../../shared/api/client';


function encodePath(value) {
  return encodeURIComponent(String(value));
}

function validateQuestions(value) {
  if (!Array.isArray(value)) {
    throw new ApiError({ message: '题目列表响应格式错误', code: 1012, details: value });
  }
  value.forEach((question) => {
    if (
      !question
      || typeof question !== 'object'
      || typeof question.id !== 'string'
      || typeof question.question !== 'string'
      || typeof question.type !== 'string'
      || !Array.isArray(question.knowledgePoints)
    ) {
      throw new ApiError({ message: '题目响应格式错误', code: 1012, details: question });
    }
  });
  return value;
}

function validateHint(value) {
  if (typeof value === 'string' && value) return value;
  if (value && typeof value.hint === 'string' && value.hint) return value;
  throw new ApiError({ message: '题目提示响应格式错误', code: 1012, details: value });
}

export const getQuestion = (courseId, taskId, { signal } = {}) =>
  request(`/courses/${encodePath(courseId)}/tasks/${encodePath(taskId)}/questions`, {
    signal,
    validate: validateQuestions,
  });

export const getTaskHint = (courseId, taskId, questionId, { signal } = {}) => {
  const params = new URLSearchParams({ questionId: String(questionId) });
  return request(
    `/courses/${encodePath(courseId)}/tasks/${encodePath(taskId)}/hint?${params}`,
    { signal, validate: validateHint },
  );
};

export const submitAnswer = (courseId, taskId, payload, { signal } = {}) =>
  request(`/courses/${encodePath(courseId)}/tasks/${encodePath(taskId)}/submit`, {
    method: 'POST',
    body: JSON.stringify(payload),
    signal,
  });
