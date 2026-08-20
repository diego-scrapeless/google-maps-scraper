import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { normalizePlace, scrape } from './maps-scraper.mjs';

test('normalizePlace trims and keeps phone-shaped values', () => {
  const record = normalizePlace({
    title: ' Example Plumbing ',
    phone: ' (512) 555-0100 ',
    extensions: [' Onsite services '],
  });

  assert.equal(record.title, 'Example Plumbing');
  assert.equal(record.phone, '(512) 555-0100');
  assert.equal(record.phone_note, null);
  assert.deepEqual(record.extensions, ['Onsite services']);
});

test('normalizePlace keeps seven-digit local phones', () => {
  const record = normalizePlace({ phone: ' 555-0123 ' });

  assert.equal(record.phone, '555-0123');
  assert.equal(record.phone_note, null);
});

test('normalizePlace keeps non-US phone formats', () => {
  for (const value of ['+33 1 42 68 53', '+49 (30) 1234/56']) {
    const record = normalizePlace({ phone: ` ${value} ` });

    assert.equal(record.phone, value);
    assert.equal(record.phone_note, null);
  }
});

test('normalizePlace keeps phones written with Unicode decimal digits', () => {
  const record = normalizePlace({ phone: ' +٩٧١ 2 123 4567 ' });

  assert.equal(record.phone, '+٩٧١ 2 123 4567');
  assert.equal(record.phone_note, null);
});

test('normalizePlace routes labels and hours to phone_note', () => {
  for (const value of ['Online estimates', 'Open 24 hours', 'Closes 6 PM']) {
    const record = normalizePlace({ phone: `  ${value}  ` });

    assert.equal(record.phone, null);
    assert.equal(record.phone_note, value);
  }
});

test('scrape dedups by trimmed title and contact value', async () => {
  const pages = [
    {
      result: {
        local_results: {
          places: [
            { title: ' Example Plumbing ', phone: '  Online estimates  ' },
            { title: 'Example Plumbing', phone: 'Online estimates' },
          ],
        },
      },
    },
    {
      result: {
        local_results: {
          places: [
            { title: 'Example Plumbing', phone: ' (512) 555-0100 ' },
            { title: ' Example Plumbing ', phone: '(512) 555-0100' },
          ],
        },
      },
    },
  ];

  const originalFetch = globalThis.fetch;
  const originalKey = process.env.SCRAPELESS_API_KEY;
  const originalError = console.error;
  let index = 0;

  process.env.SCRAPELESS_API_KEY = 'test-key';
  globalThis.fetch = async () => ({
    ok: true,
    json: async () => pages[index++],
  });
  console.error = () => {};

  try {
    const rows = await scrape('plumbers in austin', 2);
    assert.deepEqual(
      rows.map((row) => [row.title, row.phone, row.phone_note]),
      [
        ['Example Plumbing', null, 'Online estimates'],
        ['Example Plumbing', '(512) 555-0100', null],
      ],
    );
  } finally {
    if (originalKey === undefined) {
      delete process.env.SCRAPELESS_API_KEY;
    } else {
      process.env.SCRAPELESS_API_KEY = originalKey;
    }
    globalThis.fetch = originalFetch;
    console.error = originalError;
  }
});

test('maps-scraper source stays text-safe with no NUL bytes', () => {
  const source = readFileSync(new URL('./maps-scraper.mjs', import.meta.url), 'utf8');
  assert.equal(source.includes('\0'), false);
});
