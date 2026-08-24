import { test, expect } from '@playwright/test';
import fs from 'node:fs/promises';
import path from 'node:path';

const courses = [
  { id: 'course-1', name: '数据结构', progress: 40, time: '30 分钟', chapters: 3 },
  { id: 'course-2', name: '计算机网络', progress: 20, time: '15 分钟', chapters: 2 },
  { id: 'course-3', name: '操作系统', progress: 70, time: '45 分钟', chapters: 4 },
  { id: 'course-4', name: '数据库', progress: 10, time: '10 分钟', chapters: 1 },
];

const graph = {
  nodes: [
    { id: 'root', label: '数据结构', type: 'center', x: 160, y: 80 },
    { id: 'array', label: '数组', type: 'mastered', x: 80, y: 220, proficiency: 3 },
    { id: 'tree', label: '树', type: 'learning', x: 240, y: 220, proficiency: 1 },
  ],
  edges: [
    { from: 'root', to: 'array' },
    { from: 'root', to: 'tree' },
  ],
};

const wrongAnswers = Array.from({ length: 11 }, (_, index) => ({
  id: `wrong-${index + 1}`,
  questionId: `question-${index + 1}`,
  topic: `分页错题 ${index + 1}`,
  tag: '数组',
  date: '2026-07-15',
  courseId: 'course-1',
}));

const originalVariantStem = '前序遍历首先访问哪个结点？';
const generatedVariant = {
  id: 'variant-generated-1',
  type: 'choice',
  question: '后序遍历最后访问哪个结点？',
  options: [
    { key: 'A', text: '根结点' },
    { key: 'B', text: '叶结点' },
  ],
  hint: '回忆后序遍历的访问顺序。',
  knowledgePoints: ['树的遍历'],
};

function envelope(data) {
  return { code: 0, message: 'success', data, requestId: 'e2e-request' };
}

async function mockApi(page) {
  let variantJobRequests = 0;
  let variantJobCompleted = false;
  await page.route(url => url.pathname.startsWith('/api/'), async route => {
    const url = new URL(route.request().url());
    const pathname = url.pathname;
    const method = route.request().method();
    let data;
    if (pathname === '/api/auth/session') {
      data = { id: 'user-1', name: '测试用户' };
    } else if (pathname === '/api/courses') {
      data = courses;
    } else if (pathname === '/api/courses/course-1/knowledge-graph') {
      data = graph;
    } else if (pathname === '/api/courses/course-1' && method === 'GET') {
      data = {
        id: 'course-1',
        name: '数据结构',
        totalTime: '0小时0分钟',
        todayTasks: 0,
        mastery: 0,
        tasks: [],
      };
    } else if (pathname === '/api/wrong-answers' && method === 'GET') {
      const pageNumber = Number(url.searchParams.get('page') || 1);
      const pageSize = Number(url.searchParams.get('pageSize') || 10);
      const start = (pageNumber - 1) * pageSize;
      data = {
        items: wrongAnswers.slice(start, start + pageSize),
        page: pageNumber,
        pageSize,
        total: wrongAnswers.length,
        reviewedCount: 2,
      };
    } else if (
      pathname === '/api/courses/course-1/algorithm-jobs/latest'
      && url.searchParams.get('kind') === 'practice_planning'
    ) {
      data = {
        id: 'failed-plan',
        kind: 'practice_planning',
        status: 'failed',
        stage: 'failed',
        progress: 100,
        attempts: 3,
        error: '规划服务暂时失败',
        errorCode: 7002,
      };
    } else if (pathname === '/api/llm/plan/course-1' && method === 'POST') {
      data = {
        id: 'retry-plan',
        kind: 'practice_planning',
        status: 'pending',
        stage: 'queued',
        progress: 0,
        attempts: 0,
      };
    } else if (pathname === '/api/algorithm-jobs/retry-plan') {
      data = {
        id: 'retry-plan',
        kind: 'practice_planning',
        status: 'completed',
        stage: 'persisted',
        progress: 100,
        attempts: 1,
      };
    } else if (pathname === '/api/questions/question-1/variants' && method === 'GET') {
      data = variantJobCompleted ? [generatedVariant] : [];
    } else if (pathname === '/api/llm/variants/question-1' && method === 'POST') {
      data = {
        id: 'variant-job-1',
        kind: 'variant_generation',
        status: 'pending',
        stage: 'queued',
        progress: 0,
        attempts: 0,
      };
    } else if (pathname === '/api/algorithm-jobs/variant-job-1' && method === 'GET') {
      variantJobRequests += 1;
      if (variantJobRequests === 1) {
        data = {
            id: 'variant-job-1',
            kind: 'variant_generation',
            status: 'running',
            stage: 'diagnosing',
            progress: 20,
            attempts: 1,
          };
      } else {
        variantJobCompleted = true;
        data = {
            id: 'variant-job-1',
            kind: 'variant_generation',
            status: 'completed',
            stage: 'persisted',
            progress: 100,
            attempts: 1,
            result: { requestedCount: 3, generatedCount: 1, warnings: [] },
          };
      }
    } else {
      await route.fulfill({
        status: 404,
        contentType: 'application/json',
        body: JSON.stringify({ code: 1004, message: 'not found', data: null, requestId: 'e2e-request' }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope(data)),
    });
  });
}

async function optionalScreenshot(page, name) {
  const outputDir = process.env.E2E_SCREENSHOT_DIR;
  if (!outputDir) return;
  await fs.mkdir(outputDir, { recursive: true });
  await page.screenshot({ path: path.join(outputDir, name), fullPage: true });
}

test.beforeEach(async ({ page }) => {
  page.on('console', message => {
    if (message.type() === 'error') console.error(`[browser console] ${message.text()}`);
  });
  page.on('pageerror', error => console.error(`[browser pageerror] ${error.message}`));
  page.on('response', response => {
    if (response.status() >= 400) console.error(`[browser response] ${response.status()} ${response.url()}`);
  });
  await mockApi(page);
});

test('selects a real course and renders every graph node', async ({ page }) => {
  await page.goto('/#/knowledge-graph');

  await expect(page.getByRole('heading', { name: '选择知识图谱课程' })).toBeVisible();
  await page.getByRole('button', { name: /数据结构/ }).click();

  await expect(page).toHaveURL(/#\/knowledge-graph\/course-1$/);
  const nodes = page.locator('.kg-svg g[role="button"]');
  await expect(nodes).toHaveCount(graph.nodes.length);
  await page.getByRole('button', { name: '查看知识点：数组' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toBeHidden();
  await optionalScreenshot(page, 'knowledge-graph.png');
});

test('opens the complete course list as a keyboard-dismissable dialog', async ({ page }) => {
  await page.goto('/#/home');

  await page.getByRole('button', { name: /全部/ }).click();
  const dialog = page.getByRole('dialog', { name: '全部课程' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: /数据库/ })).toBeVisible();
  await optionalScreenshot(page, 'home-courses-dialog.png');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
});

test('recovers a failed planning job after refresh and retries with a new request', async ({ page }) => {
  await page.goto('/#/course/course-1');

  const dialog = page.getByRole('dialog', { name: '后续处理未完成' });
  await expect(dialog).toContainText('规划服务暂时失败');
  const retryRequest = page.waitForRequest(request => (
    request.method() === 'POST'
    && new URL(request.url()).pathname === '/api/llm/plan/course-1'
    && Boolean(request.headers()['idempotency-key'])
  ));
  await dialog.getByRole('button', { name: '重新生成规划' }).click();
  await retryRequest;
  await expect(page.getByRole('dialog', { name: '学习规划已生成' })).toBeVisible();
  await expect(page.getByRole('button', { name: '查看完整规划' })).toBeEnabled();
});

test('loads wrong answers from the next server page without hiding existing items', async ({ page }) => {
  await page.goto('/#/wrong-answers/course-1');

  await expect(page.locator('.wrong-item')).toHaveCount(10);
  await page.locator('.wa-load-more').scrollIntoViewIfNeeded();
  await expect(page.locator('.wrong-item')).toHaveCount(wrongAnswers.length);
  await expect(page.getByText('已加载全部错题')).toBeVisible();
});

test('observes diagnosis before rendering a grounded generated variant', async ({ page }) => {
  const enqueueRequest = page.waitForRequest(request => (
    request.method() === 'POST'
    && new URL(request.url()).pathname === '/api/llm/variants/question-1'
    && Boolean(request.headers()['idempotency-key'])
  ));

  await page.goto('/#/variant-practice/question-1');
  await enqueueRequest;

  const progress = page.getByRole('status');
  await expect(progress).toContainText('分析错误原因');
  await expect(progress).toContainText('20%');
  await expect(page.getByText(generatedVariant.question)).toBeVisible();
  await expect(page.getByText(originalVariantStem)).toHaveCount(0);
});
