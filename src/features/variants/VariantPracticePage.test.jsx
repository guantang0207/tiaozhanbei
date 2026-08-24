import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';

import { ApiError } from '../../shared/api/errors';
import {
  generateVariants,
  getVariantQuestions,
  submitVariantAnswer,
  waitForAlgorithmJob,
} from '../../shared/api/client';
import VariantPracticePage from './VariantPracticePage';

vi.mock('../../shared/api/client', async importOriginal => {
  const actual = await importOriginal();
  return {
    ...actual,
    generateVariants: vi.fn(),
    getVariantQuestions: vi.fn(),
    submitVariantAnswer: vi.fn(),
    waitForAlgorithmJob: vi.fn(),
  };
});

const variantQuestion = {
  id: 'variant-1',
  question: '新生成的变式题',
  type: 'choice',
  options: [
    { key: 'A', text: '正确选项' },
    { key: 'B', text: '干扰选项' },
  ],
  hint: '先回忆定义',
  knowledgePoints: ['树的遍历'],
};

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function renderVariantPage({ withNavigation = false } = {}) {
  return render(
    <MemoryRouter initialEntries={['/variant-practice/source-1']}>
      {withNavigation && <Link to="/variant-practice/source-2">切换题目</Link>}
      <Routes>
        <Route path="/variant-practice/:id" element={<VariantPracticePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('VariantPracticePage generation lifecycle', () => {
  beforeEach(() => {
    vi.mocked(getVariantQuestions).mockReset();
    vi.mocked(generateVariants).mockReset();
    vi.mocked(waitForAlgorithmJob).mockReset();
    vi.mocked(submitVariantAnswer).mockReset();
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('reports all generation stages and shows partial-generation warnings', async () => {
    const jobCompletion = deferred();
    let reportProgress;
    vi.mocked(getVariantQuestions)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([variantQuestion]);
    vi.mocked(generateVariants).mockResolvedValue({ id: 'job-1' });
    vi.mocked(waitForAlgorithmJob).mockImplementation((_id, options) => {
      reportProgress = options.onProgress;
      return jobCompletion.promise;
    });

    renderVariantPage();
    await waitFor(() => expect(reportProgress).toEqual(expect.any(Function)));

    const stages = [
      ['queued', 0, '等待生成'],
      ['preparing_input', 10, '准备错题上下文'],
      ['diagnosing', 20, '分析错误原因'],
      ['generating', 50, '生成针对性变式题'],
      ['validating', 70, '校验题目质量'],
      ['persisting', 85, '保存变式题'],
    ];
    for (const [stage, progress, label] of stages) {
      act(() => reportProgress({ stage, progress }));
      expect(screen.getByRole('status')).toHaveTextContent(new RegExp(`${label}\\s*${progress}%`));
    }

    await act(async () => jobCompletion.resolve({
      status: 'completed',
      result: {
        requestedCount: 3,
        generatedCount: 1,
        warnings: ['仅生成 1 道通过校验的变式题'],
      },
    }));

    expect(await screen.findByText('新生成的变式题')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('仅生成 1 道通过校验的变式题');
  });

  it('shows the backend provider error without a mock fallback', async () => {
    vi.mocked(getVariantQuestions).mockResolvedValue([]);
    vi.mocked(generateVariants).mockRejectedValue(new ApiError({
      code: 7001,
      message: '智能变式服务未配置',
    }));

    renderVariantPage();

    expect(await screen.findByRole('alert')).toHaveTextContent('智能变式服务未配置');
    expect(screen.queryByText(/示例变式/)).not.toBeInTheDocument();
  });

  it('aborts the active load and does not enqueue after unmount', async () => {
    const initialQuery = deferred();
    let querySignal;
    vi.mocked(getVariantQuestions).mockImplementationOnce((_id, { signal }) => {
      querySignal = signal;
      return initialQuery.promise;
    });

    const view = renderVariantPage();
    await waitFor(() => expect(querySignal).toBeInstanceOf(AbortSignal));
    view.unmount();
    expect(querySignal.aborted).toBe(true);

    await act(async () => initialQuery.resolve([]));
    expect(generateVariants).not.toHaveBeenCalled();
  });

  it('uses a fresh controller but the same idempotency key when retrying generation', async () => {
    const calls = [];
    vi.mocked(getVariantQuestions).mockResolvedValue([]);
    vi.mocked(generateVariants)
      .mockImplementationOnce((_id, options) => {
        calls.push(options);
        throw new ApiError({ code: 7001, message: '首次生成失败' });
      })
      .mockImplementationOnce((_id, options) => {
        calls.push(options);
        throw new ApiError({ code: 7001, message: '再次生成失败' });
      });

    renderVariantPage();
    fireEvent.click(await screen.findByRole('button', { name: '重新加载' }));
    await screen.findByText('再次生成失败');

    expect(calls).toHaveLength(2);
    expect(calls[0].idempotencyKey).toEqual(expect.any(String));
    expect(calls[0].idempotencyKey.length).toBeGreaterThan(0);
    expect(calls[1].signal).not.toBe(calls[0].signal);
    expect(calls[1].idempotencyKey).toBe(calls[0].idempotencyKey);
  });

  it('aborts an active generation POST when the page unmounts', async () => {
    const generation = deferred();
    let generationSignal;
    vi.mocked(getVariantQuestions).mockResolvedValue([]);
    vi.mocked(generateVariants).mockImplementation((_id, { signal }) => {
      generationSignal = signal;
      return generation.promise;
    });

    const view = renderVariantPage();
    await waitFor(() => expect(generationSignal).toBeInstanceOf(AbortSignal));
    view.unmount();

    expect(generationSignal.aborted).toBe(true);
    await act(async () => generation.resolve({ id: 'cancelled-generation-job' }));
    expect(waitForAlgorithmJob).not.toHaveBeenCalled();
  });

  it('aborts polling on route change and ignores its stale progress and completion', async () => {
    const staleCompletion = deferred();
    let staleProgress;
    let pollingSignal;
    vi.mocked(getVariantQuestions).mockImplementation(questionId => (
      questionId === 'source-1'
        ? Promise.resolve([])
        : Promise.resolve([{ ...variantQuestion, id: 'variant-2', question: '新路由题目' }])
    ));
    vi.mocked(generateVariants).mockResolvedValue({ id: 'stale-job' });
    vi.mocked(waitForAlgorithmJob).mockImplementation((_id, options) => {
      staleProgress = options.onProgress;
      pollingSignal = options.signal;
      return staleCompletion.promise;
    });

    renderVariantPage({ withNavigation: true });
    await waitFor(() => expect(pollingSignal).toBeInstanceOf(AbortSignal));
    fireEvent.click(screen.getByRole('link', { name: '切换题目' }));
    expect(await screen.findByText('新路由题目')).toBeInTheDocument();
    expect(pollingSignal.aborted).toBe(true);

    await act(async () => {
      staleProgress({ stage: 'validating', progress: 70 });
      staleCompletion.resolve({
        status: 'completed',
        result: {
          requestedCount: 3,
          generatedCount: 1,
          warnings: ['旧路由的部分成功提示'],
        },
      });
    });
    expect(screen.queryByText('旧路由的部分成功提示')).not.toBeInTheDocument();
    expect(screen.queryByText('校验题目质量')).not.toBeInTheDocument();
    expect(screen.getByText('新路由题目')).toBeInTheDocument();
  });

  it('does not let an aborted route load replace questions from the current route', async () => {
    const staleQuery = deferred();
    vi.mocked(getVariantQuestions).mockImplementation(questionId => {
      if (questionId === 'source-1') return staleQuery.promise;
      return Promise.resolve([{ ...variantQuestion, id: 'variant-2', question: '当前路由的变式题' }]);
    });

    renderVariantPage({ withNavigation: true });
    fireEvent.click(screen.getByRole('link', { name: '切换题目' }));
    expect(await screen.findByText('当前路由的变式题')).toBeInTheDocument();

    await act(async () => staleQuery.resolve([{ ...variantQuestion, question: '已经过期的变式题' }]));
    expect(screen.queryByText('已经过期的变式题')).not.toBeInTheDocument();
    expect(screen.getByText('当前路由的变式题')).toBeInTheDocument();
  });

  it('clears completed question state when the same component changes source route', async () => {
    const sourceTwoQuestion = {
      ...variantQuestion,
      id: 'variant-2',
      question: 'source-2 的新题目',
      hint: 'source-2 提示',
    };
    vi.mocked(getVariantQuestions).mockImplementation(questionId => Promise.resolve(
      questionId === 'source-1' ? [variantQuestion] : [sourceTwoQuestion],
    ));
    vi.mocked(submitVariantAnswer).mockImplementation(variantId => Promise.resolve({
      correct: true,
      correctAnswer: 'A',
      explanation: `${variantId} 解析`,
      addedToWrong: false,
    }));

    renderVariantPage({ withNavigation: true });
    fireEvent.click(await screen.findByRole('button', { name: '提示' }));
    fireEvent.click(screen.getByRole('button', { name: /正确选项/ }));
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    expect(await screen.findByText('variant-1 解析')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看结果' }));
    expect(await screen.findByRole('heading', { name: '已完成全部变式练习' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '知识点' }));
    expect(screen.getByRole('heading', { name: '相关知识点' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('link', { name: '切换题目' }));
    expect(await screen.findByText('source-2 的新题目')).toBeInTheDocument();
    expect(screen.queryByText('variant-1 解析')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '已完成全部变式练习' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '相关知识点' })).not.toBeInTheDocument();
    expect(screen.queryByText('先回忆定义')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /正确选项/ })).not.toHaveClass('selected');

    fireEvent.click(screen.getByRole('button', { name: /正确选项/ }));
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    expect(await screen.findByText('variant-2 解析')).toBeInTheDocument();
    expect(screen.queryByText('正确（提示）')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看结果' }));
    expect(await screen.findByText('正确 1 / 1 题')).toBeInTheDocument();
  });

  it('aborts a stale answer on route change without letting it overwrite the new submission', async () => {
    const staleAnswer = deferred();
    const currentAnswer = deferred();
    const answerSignals = [];
    vi.mocked(getVariantQuestions).mockImplementation(questionId => Promise.resolve([{
      ...variantQuestion,
      id: questionId === 'source-1' ? 'variant-1' : 'variant-2',
      question: questionId === 'source-1' ? '旧路由题目' : '当前路由题目',
    }]));
    vi.mocked(submitVariantAnswer)
      .mockImplementationOnce((_id, _payload, { signal }) => {
        answerSignals.push(signal);
        return staleAnswer.promise;
      })
      .mockImplementationOnce((_id, _payload, { signal }) => {
        answerSignals.push(signal);
        return currentAnswer.promise;
      });

    renderVariantPage({ withNavigation: true });
    fireEvent.click(await screen.findByRole('button', { name: /正确选项/ }));
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    await waitFor(() => expect(answerSignals).toHaveLength(1));

    fireEvent.click(screen.getByRole('link', { name: '切换题目' }));
    expect(await screen.findByText('当前路由题目')).toBeInTheDocument();
    expect(answerSignals[0].aborted).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /正确选项/ }));
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));
    await waitFor(() => expect(answerSignals).toHaveLength(2));
    expect(answerSignals[1].aborted).toBe(false);

    await act(async () => staleAnswer.resolve({
      correct: false,
      correctAnswer: 'B',
      explanation: '旧路由迟到解析',
      addedToWrong: true,
    }));
    expect(screen.queryByText('旧路由迟到解析')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '提交中...' })).toBeDisabled();
    expect(answerSignals[1].aborted).toBe(false);

    await act(async () => currentAnswer.resolve({
      correct: true,
      correctAnswer: 'A',
      explanation: '当前路由解析',
      addedToWrong: false,
    }));
    expect(await screen.findByText('当前路由解析')).toBeInTheDocument();
  });

  it('keeps the existing answer submission flow after generated questions load', async () => {
    vi.mocked(getVariantQuestions).mockResolvedValue([variantQuestion]);
    vi.mocked(submitVariantAnswer).mockResolvedValue({
      correct: true,
      correctAnswer: 'A',
      explanation: '前序遍历先访问根节点。',
      addedToWrong: false,
    });

    renderVariantPage();
    fireEvent.click(await screen.findByRole('button', { name: /正确选项/ }));
    fireEvent.click(screen.getByRole('button', { name: '提交答案' }));

    expect(await screen.findByText('前序遍历先访问根节点。')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '查看结果' })).toBeInTheDocument();
  });
});
