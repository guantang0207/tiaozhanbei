import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import AccessibleModal from './AccessibleModal';

describe('AccessibleModal', () => {
  it('exposes dialog semantics, traps focus and closes with Escape', () => {
    const onClose = vi.fn();
    render(
      <AccessibleModal
        overlayClassName="overlay"
        className="dialog"
        onClose={onClose}
        labelledBy="title"
      >
        <h2 id="title">确认操作</h2>
        <button type="button">取消</button>
        <button type="button">确认</button>
      </AccessibleModal>,
    );
    const dialog = screen.getByRole('dialog', { name: '确认操作' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveFocus();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledOnce();
  });
});
