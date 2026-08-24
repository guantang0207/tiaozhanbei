export class ApiError extends Error {
  constructor({ message, code, status = 0, httpStatus = status, requestId = '', details = null, cause }) {
    super(message, { cause });
    this.name = 'ApiError';
    this.code = code;
    this.status = httpStatus;
    this.httpStatus = httpStatus;
    this.requestId = requestId;
    this.details = details;
  }
}

export class RequestCancelledError extends Error {
  constructor(cause) {
    super('请求已取消', { cause });
    this.name = 'RequestCancelledError';
  }
}

export function isRequestCancelled(error) {
  return error instanceof RequestCancelledError;
}
