import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import useAbortableLoader from './useAbortableLoader';

function Harness({ loader }) {
  const run = useAbortableLoader(loader);
  return <button onClick={() => void run()}>加载</button>;
}

describe('useAbortableLoader', () => {
  it('cancels the previous request on retry and the latest request on unmount', async () => {
    const signals = [];
    const loader = vi.fn(({ signal }) => {
      signals.push(signal);
      return new Promise(resolve => signal.addEventListener('abort', resolve, { once: true }));
    });
    const view = render(<Harness loader={loader} />);

    fireEvent.click(screen.getByRole('button', { name: '加载' }));
    fireEvent.click(screen.getByRole('button', { name: '加载' }));
    await waitFor(() => expect(signals[0].aborted).toBe(true));
    expect(signals[1].aborted).toBe(false);

    view.unmount();
    expect(signals[1].aborted).toBe(true);
  });
});
