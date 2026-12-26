import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpApi } from './http';

describe('createHttpApi', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('sends X-EngiBridge-Token header and parses JSON responses', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ status: 'ok', version: '0.1.0', mock: false }),
    });
    vi.stubGlobal('fetch', fetchMock);

    const client = createHttpApi({ baseUrl: 'http://127.0.0.1:9999', token: 'abc123' });
    const res = await client.health();
    expect(res.status).toBe('ok');
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:9999/api/health',
      expect.objectContaining({
        headers: expect.objectContaining({ 'X-EngiBridge-Token': 'abc123' }),
      }),
    );
  });
});
