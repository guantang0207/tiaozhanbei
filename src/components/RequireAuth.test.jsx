import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import RequireAuth from './RequireAuth';


function sessionResponse(data) {
  return new Response(JSON.stringify({
    code: 0,
    message: 'success',
    data,
    requestId: 'req-session-test',
  }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderProtectedRoute() {
  render(
    <MemoryRouter initialEntries={['/home']}>
      <Routes>
        <Route element={<RequireAuth />}>
          <Route path="/home" element={<div>受保护内容</div>} />
        </Route>
        <Route path="/auth" element={<div>登录页面</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('RequireAuth', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('redirects a successful anonymous session response to login', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => sessionResponse(null)));

    renderProtectedRoute();

    expect(await screen.findByText('登录页面')).toBeInTheDocument();
    expect(screen.queryByText('受保护内容')).not.toBeInTheDocument();
  });

  it('renders protected content for an authenticated session', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => sessionResponse({
      id: 'user-1',
      name: '测试用户',
      email: 'user@example.com',
    })));

    renderProtectedRoute();

    expect(await screen.findByText('受保护内容')).toBeInTheDocument();
  });
});
