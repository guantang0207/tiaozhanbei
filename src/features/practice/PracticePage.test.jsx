import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import PracticePage from './PracticePage';
import {
  getQuestion,
  getTaskHint,
  submitAnswer,
} from './api';

vi.mock('./api', () => ({
  getQuestion: vi.fn(),
  getTaskHint: vi.fn(),
  submitAnswer: vi.fn(),
  getErrorMessage: error => error.message,
  isRequestCancelled: () => false,
}));

vi.mock('../../hooks/useStudyTimeReporter', () => ({ default: () => 0 }));

const questions = [
  { id: 'question-1', question: '第一题', type: 'choice', options: [{ key: 'A', text: '选项一' }], knowledgePoints: [] },
  { id: 'question-2', question: '第二题', type: 'choice', options: [{ key: 'A', text: '选项二' }], knowledgePoints: [] },
  { id: 'question-3', question: '第三题', type: 'choice', options: [{ key: 'A', text: '选项三' }], knowledgePoints: [] },
];

const answerResult = { correct: true, correctAnswer: 'A', explanation: '解析', addedToWrong: false };

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function renderPracticePage() {
  return render(
    <MemoryRouter initialEntries={['/courses/course-1/tasks/task-1/practice']}>
      <Routes>
        <Route path="/courses/:courseId/tasks/:taskId/practice" element={<PracticePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function waitForFirstQuestion() {
  await screen.findByText('第一题');
}

async function answerCurrentQuestion(optionText) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(optionText) }));
  fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
  await screen.findByRole('button', { name: /下一题|查看结果/ });
}

describe('PracticePage hint tracking', () => {
  beforeEach(() => {
    vi.mocked(getQuestion).mockResolvedValue(questions);
    vi.mocked(submitAnswer).mockResolvedValue(answerResult);
    vi.mocked(getTaskHint).mockResolvedValue({ hint: '先回忆相关知识点' });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('only requests and marks a hint after 查看提示 is clicked', async () => {
    let resolveHint;
    vi.mocked(getTaskHint).mockImplementationOnce(() => new Promise(resolve => {
      resolveHint = resolve;
    }));
    renderPracticePage();
    await waitForFirstQuestion();

    expect(getTaskHint).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    expect(screen.getByRole('status')).toHaveTextContent('提示加载中...');
    resolveHint({ hint: '先回忆相关知识点' });
    expect(await screen.findByText('先回忆相关知识点')).toBeInTheDocument();

    await answerCurrentQuestion('选项一');
    await waitFor(() => expect(submitAnswer).toHaveBeenCalledWith(
      'course-1',
      'task-1',
      expect.objectContaining({ questionId: 'question-1', answer: 'A', usedHint: true }),
      expect.any(Object),
    ));
  });

  it('shows hint request failures without marking the answer as hinted', async () => {
    vi.mocked(getTaskHint).mockRejectedValueOnce(new Error('提示服务暂不可用'));
    renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('提示服务暂不可用');
    await answerCurrentQuestion('选项一');
    expect(submitAnswer).toHaveBeenCalledWith(
      'course-1',
      'task-1',
      expect.objectContaining({ usedHint: false }),
      expect.any(Object),
    );
  });

  it('resets hint state for the next question and displays follow-up scheduling at completion', async () => {
    vi.mocked(submitAnswer)
      .mockResolvedValueOnce(answerResult)
      .mockResolvedValueOnce(answerResult)
      .mockResolvedValueOnce({ ...answerResult, followUpScheduled: true });
    renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    await screen.findByText('先回忆相关知识点');
    await answerCurrentQuestion('选项一');
    fireEvent.click(screen.getByRole('button', { name: '下一题' }));
    await screen.findByText('第二题');
    expect(screen.queryByText('先回忆相关知识点')).not.toBeInTheDocument();

    await answerCurrentQuestion('选项二');
    fireEvent.click(screen.getByRole('button', { name: '下一题' }));
    await screen.findByText('第三题');
    await answerCurrentQuestion('选项三');
    fireEvent.click(screen.getByRole('button', { name: '查看结果' }));

    expect(await screen.findByText('已安排下一轮巩固练习')).toBeInTheDocument();
    expect(submitAnswer).toHaveBeenNthCalledWith(
      2,
      'course-1',
      'task-1',
      expect.objectContaining({ questionId: 'question-2', usedHint: false }),
      expect.any(Object),
    );
  });

  it('aborts a pending hint before submitting and clears its loading state', async () => {
    const pendingHint = deferred();
    let hintSignal;
    vi.mocked(getTaskHint).mockImplementationOnce((_courseId, _taskId, _questionId, { signal }) => {
      hintSignal = signal;
      return pendingHint.promise;
    });
    renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: /选项一/ }));
    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    expect(screen.getByRole('status')).toHaveTextContent('提示加载中...');
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));

    expect(hintSignal.aborted).toBe(true);
    expect(await screen.findByRole('button', { name: '下一题' })).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('ignores a stale hint that resolves after advancing to the next question', async () => {
    const pendingHint = deferred();
    vi.mocked(getTaskHint).mockImplementationOnce(() => pendingHint.promise);
    renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: /选项一/ }));
    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    fireEvent.click(await screen.findByRole('button', { name: '下一题' }));
    await screen.findByText('第二题');

    await act(async () => pendingHint.resolve({ hint: '第一题的迟到提示' }));
    expect(screen.queryByText('第一题的迟到提示')).not.toBeInTheDocument();

    await answerCurrentQuestion('选项二');
    expect(submitAnswer).toHaveBeenLastCalledWith(
      'course-1',
      'task-1',
      expect.objectContaining({ questionId: 'question-2', usedHint: false }),
      expect.any(Object),
    );
  });

  it('aborts a pending hint when the page unmounts', async () => {
    const pendingHint = deferred();
    let hintSignal;
    vi.mocked(getTaskHint).mockImplementationOnce((_courseId, _taskId, _questionId, { signal }) => {
      hintSignal = signal;
      return pendingHint.promise;
    });
    const view = renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    view.unmount();

    expect(hintSignal.aborted).toBe(true);
    await act(async () => pendingHint.resolve({ hint: '卸载后的提示' }));
  });

  it('clears a hint failure so the user can retry successfully', async () => {
    vi.mocked(getTaskHint)
      .mockRejectedValueOnce(new Error('提示服务暂不可用'))
      .mockResolvedValueOnce({ hint: '重试后的提示' });
    renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('提示服务暂不可用');
    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));

    expect(await screen.findByText('重试后的提示')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('reuses attempt IDs for identical payloads and changes them when usedHint changes', async () => {
    vi.mocked(submitAnswer)
      .mockRejectedValueOnce(new Error('第一次提交失败'))
      .mockRejectedValueOnce(new Error('第二次提交失败'))
      .mockResolvedValueOnce(answerResult);
    renderPracticePage();
    await waitForFirstQuestion();
    fireEvent.click(screen.getByRole('button', { name: /选项一/ }));

    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    await waitFor(() => expect(submitAnswer).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByRole('button', { name: '提交答案' })).not.toBeDisabled());
    const firstAttemptId = vi.mocked(submitAnswer).mock.calls[0][2].clientAttemptId;

    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    await waitFor(() => expect(submitAnswer).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole('button', { name: '提交答案' })).not.toBeDisabled());
    const retryAttemptId = vi.mocked(submitAnswer).mock.calls[1][2].clientAttemptId;
    expect(retryAttemptId).toBe(firstAttemptId);

    fireEvent.click(screen.getByRole('button', { name: '查看提示' }));
    await screen.findByText('先回忆相关知识点');
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    await waitFor(() => expect(submitAnswer).toHaveBeenCalledTimes(3));
    const hintedAttemptId = vi.mocked(submitAnswer).mock.calls[2][2].clientAttemptId;
    expect(hintedAttemptId).not.toBe(firstAttemptId);
  });

  it('reuses a view-answer attempt ID when only the ignored local answer changes', async () => {
    vi.mocked(submitAnswer)
      .mockRejectedValueOnce(new Error('查看答案失败'))
      .mockResolvedValueOnce({ ...answerResult, correct: false });
    renderPracticePage();
    await waitForFirstQuestion();

    fireEvent.click(screen.getByRole('button', { name: '不会做，看答案' }));
    await waitFor(() => expect(submitAnswer).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByRole('button', { name: '不会做，看答案' })).not.toBeDisabled());
    const firstPayload = vi.mocked(submitAnswer).mock.calls[0][2];

    fireEvent.click(screen.getByRole('button', { name: /选项一/ }));
    fireEvent.click(screen.getByRole('button', { name: '不会做，看答案' }));
    await waitFor(() => expect(submitAnswer).toHaveBeenCalledTimes(2));
    const retryPayload = vi.mocked(submitAnswer).mock.calls[1][2];

    expect(firstPayload.answer).toBeNull();
    expect(retryPayload.answer).toBeNull();
    expect(retryPayload.clientAttemptId).toBe(firstPayload.clientAttemptId);
  });

  it('resumes at the first unfinished question after re-entering a partial task', async () => {
    vi.mocked(getQuestion).mockResolvedValueOnce([
      { ...questions[0], completed: true },
      { ...questions[1], completed: false },
      { ...questions[2], completed: false },
    ]);

    renderPracticePage();

    expect(await screen.findByText('第二题')).toBeInTheDocument();
    expect(screen.queryByText('第一题')).not.toBeInTheDocument();
    expect(screen.getByText('第 2 题 / 共 3 题')).toBeInTheDocument();
  });

  it('shows completion immediately when every root question was already completed', async () => {
    vi.mocked(getQuestion).mockResolvedValueOnce(
      questions.map(question => ({ ...question, completed: true })),
    );

    renderPracticePage();

    expect(await screen.findByRole('heading', { name: '今日练习完成' })).toBeInTheDocument();
    expect(submitAnswer).not.toHaveBeenCalled();
  });

  it('skips completed gaps and finishes after the last unfinished question', async () => {
    vi.mocked(getQuestion).mockResolvedValueOnce([
      { ...questions[0], completed: false },
      { ...questions[1], completed: true },
      { ...questions[2], completed: false },
    ]);

    renderPracticePage();
    await waitForFirstQuestion();
    await answerCurrentQuestion('选项一');
    fireEvent.click(screen.getByRole('button', { name: '下一题' }));

    expect(await screen.findByText('第三题')).toBeInTheDocument();
    expect(screen.queryByText('第二题')).not.toBeInTheDocument();
    await answerCurrentQuestion('选项三');
    fireEvent.click(screen.getByRole('button', { name: '查看结果' }));

    expect(await screen.findByRole('heading', { name: '今日练习完成' })).toBeInTheDocument();
    expect(submitAnswer).toHaveBeenCalledTimes(2);
  });
});
