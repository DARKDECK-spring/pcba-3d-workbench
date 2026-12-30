const paths = {
  new:'M8 3v10M3 8h10', minus:'M3 8h10', close:'M3 3l10 10M13 3L3 13',
  rebuild:'M2 7a6 6 0 0 1 10-3l2 2m0-4v4h-4M14 9a6 6 0 0 1-10 3l-2-2m0 4v-4h4',
  run:'M4 2l9 6-9 6Z', export:'M8 10V1m-3 3 3-3 3 3M2 9v5h12V9',
  download:'M8 1v9m-3-3 3 3 3-3M2 10v4h12v-4',
  folder:'M1 13V3h5l2 2h6v2M1 13l2-6h12l-2 6Z',
  layers:'M1 5l7-4 7 4-7 4ZM1 8l7 4 7-4M1 11l7 4 7-4',
  eye:'M1 8Q8-2 15 8Q8 18 1 8ZM10 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  hidden:'M2 2l12 12M1 8q1-2 3-3m3-2q5 0 8 5l-2 2M2 10q4 4 8 2',
  cube:'M8 1l6 3.5v7L8 15l-6-3.5v-7ZM2 4.5 8 8l6-3.5M8 8v7',
  plane:'M2 2h12v12H2ZM5 5h2v3H5Zm5 5h1m0-5h.1M5 11h.1',
  camera:'M1 5h3l1-2h6l1 2h3v9H1ZM11 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  diff:'M4 5v6m0 0a2 2 0 1 0 0 4 2 2 0 1 0 0-4ZM4 1a2 2 0 1 0 0 4 2 2 0 1 0 0-4ZM6 11c1-5 6-2 6-6m0-4a2 2 0 1 0 0 4 2 2 0 1 0 0-4Z',
  chip:'M3 3h10v10H3ZM6 6h4v4H6ZM6 1v2m4-2v2M6 13v2m4-2v2M1 6h2M1 10h2m10-4h2m-2 4h2',
  shield:'M8 1l6 2v5q0 4-6 7-6-3-6-7V3ZM5 8l2 2 4-4',
  search:'M11 6.5a4.5 4.5 0 1 1-9 0 4.5 4.5 0 1 1 9 0ZM10 10l4 4',
  settings:'M2 4h3m3 0h6M2 12h6m3 0h3M5 2h3v4H5Zm3 8h3v4H8Z',
  sun:'M11 8a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM8 1v1m0 12v1M1 8h1m12 0h1M3 3l1 1m8 8 1 1M3 13l1-1m8-8 1-1',
  moon:'M14 10A6 6 0 0 1 6 2a6.2 6.2 0 1 0 8 8Z',
  console:'M2 4l4 4-4 4m6 0h6', layout:'M1 2h14v12H1ZM5 2v12m6-12v12M5 10h6',
  right:'M6 3l5 5-5 5', left:'M10 3 5 8l5 5', up:'M3 10l5-5 5 5', down:'M3 6l5 5 5-5',
  fit:'M1 6V2h4m6 0h4v4m0 4v4h-4m-6 0H1v-4M6 6h4v4H6Z',
  table:'M1 2h14v12H1ZM1 6h14M1 10h14M6 6v8',
  copy:'M6 5h8v10H6ZM3 11H2V1h8v1', open:'M8 3H2v11h11V8M10 1h5v5M15 1 7 9',
  warning:'M8 1 1 14h14ZM8 6v3m0 2v.1', trash:'M2 4h12M6 2h4M4 4l1 10h6l1-10M8 7v4',
  edit:'M2 11l9-9 3 3-9 9H2Zm7-7 3 3', pin:'M3 3h10v6H3Zm3 6v5m4-5v5',
  port:'M1 4h14v8H1ZM5 8h6', time:'M14 8a6 6 0 1 1-12 0 6 6 0 1 1 12 0ZM8 4v4l3 1',
  link:'M6 5l2-2a3.5 3.5 0 0 1 5 5l-2 2m-1 1-2 2a3.5 3.5 0 0 1-5-5l2-2m1 4 4-4',
  file:'M3 1h6l4 4v10H3ZM9 1v4h4M6 9h4m-4 3h3',
  grid:'M2 2h12v12H2ZM6 2v12m4-12v12M2 6h12M2 10h12'
};
export function icon(name) {
  if (name === 'brand') return '<svg width="26" height="26" viewBox="0 0 26 26" fill="none" aria-hidden="true"><path fill="#60a5fa" d="M13 1 25 7.5 13 14 1 7.5Z"/><path fill="#2563eb" d="M1 10.5 12 16.5V25L1 19Z"/><path fill="#3b82f6" d="M14 16.5 25 10.5V19L14 25Z"/><path d="m8 7.5 5 2.6L18 7.5 13 5Z" fill="#dbeafe"/></svg>';
  return paths[name] ? `<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>` : '';
}
