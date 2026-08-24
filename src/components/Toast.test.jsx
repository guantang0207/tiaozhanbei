import { act, render, screen } from '@testing-library/react';
import { useEffect } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider, useToast } from './Toast';

function Trigger() {
  const { showToast } = useToast();
  useEffect(() => showToast('已保存'), [showToast]);
  return null;
}

describe('ToastProvider', () => {
  afterEach(() => vi.useRealTimers());

  it('owns and clears toast timers inside the provider lifecycle', () => {
    vi.useFakeTimers();
    const view = render(<ToastProvider><Trigger /></ToastProvider>);
    expect(screen.getByText('已保存')).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(2500));
    expect(screen.queryByText('已保存')).not.toBeInTheDocument();
    view.unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
