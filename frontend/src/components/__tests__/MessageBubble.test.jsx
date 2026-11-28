import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { normalizeModelText } from '../../utils/normalizeModelText';
import MessageBubble from '../MessageBubble';

describe('normalizeModelText & MessageBubble rendering', () => {
  it('replaces U+202F/unicode spaces and U+2010/U+2011 hyphens while preserving newlines, m², and ™', () => {
    const raw = 'Line1:\ne3d305\u2011ssj\u202fgoku\u202fgood\u2010ok\u00a05m² Docent™';
    expect(normalizeModelText(raw)).toBe('Line1:\ne3d305-ssj goku good-ok 5m² Docent™');
  });

  it('normalizes assistant message text inside MessageBubble', () => {
    render(
      <MessageBubble
        role="assistant"
        content={'e3d305\u2011ssj\u202fgoku\u202fgood 5m² Docent™'}
      />
    );
    expect(screen.getByText('e3d305-ssj goku good 5m² Docent™')).toBeDefined();
  });
});
