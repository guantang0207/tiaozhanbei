import { test, expect } from '@playwright/test';


test('default Vite proxy reaches the real backend and completes registration', async ({
  page,
  request,
}) => {
  const pageErrors = [];
  const consoleErrors = [];
  const apiFailures = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  page.on('console', message => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });
  page.on('response', response => {
    if (response.url().includes('/api/') && response.status() >= 400) {
      apiFailures.push(`${response.status()} ${response.url()}`);
    }
  });

  const health = await request.get('/api/health');
  expect(health.status()).toBe(200);
  expect((await health.json()).data.status).toBe('ok');

  const anonymous = await request.get('/api/auth/session');
  expect(anonymous.status()).toBe(200);
  expect((await anonymous.json()).data).toBeNull();

  await page.goto('/#/auth');
  await page.getByRole('tab', { name: '注册' }).click();
  const unique = `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  await page.getByLabel('昵称').fill('真实集成测试');
  await page.getByLabel('邮箱').fill(`real-e2e-${unique}@example.com`);
  await page.getByLabel('密码', { exact: true }).fill('Real-e2e-pass-123');
  await page.getByLabel('确认密码').fill('Real-e2e-pass-123');
  await page.getByRole('button', { name: '创建账号' }).click();

  await expect(page).toHaveURL(/#\/home$/);
  await expect(page.getByRole('heading', { name: '学习工作台' })).toBeVisible();
  await expect(page.getByRole('button', { name: '新建课程' })).toBeVisible();
  expect(apiFailures).toEqual([]);
  expect(pageErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});
