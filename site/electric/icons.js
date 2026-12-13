const icon = (name, size = 18) =>
  `<svg width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24" aria-hidden="true">${
    {
      copy: '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M15 5V3H3v12h2"/>',
      play: '<path fill="currentColor" d="M6 4v16l14-8z"/>',
      next: '<path d="M3 12h17m-7-7 7 7-7 7"/>',
      out: '<path d="M5 19 19 5M6 5h13v13"/>',
      close: '<path d="m5 5 14 14M5 19 19 5"/>',
      pad: '<path d="M7 6h10q3 0 4 6l1 6q-1 4-6-2H8q-5 6-6 2l1-6q1-6 4-6Z"/><path d="M5 11h6m-3-3v6m7-2h2m0-2h2"/>',
      steam:
        '<circle cx="16" cy="8" r="5"/><circle cx="16" cy="8" r="2"/><circle cx="8" cy="17" r="4"/><path d="M2 14l7 3M8 13l3-5m1 9 5-4"/>',
      cube: '<path d="m12 2 9 5v10l-9 5-9-5V7Zm0 20V12L3 7m9 5 9-5"/>',
      shuffle:
        '<path d="M2 6h4c5 0 7 12 12 12h4m-4-4 4 4-4 4M2 18h4c2 0 3-2 4-3m4-6c1-2 2-3 4-3h4m-4-4 4 4-4 4"/>',
      bars: '<path d="M2 5h20M2 12h20M2 19h20"/>',
      pause: '<path stroke-width="5" d="M8 4v16m8-16v16"/>',
    }[name]
  }</svg>`
const bot = `<svg class="bot" aria-hidden="true" viewBox="0 0 34 28" fill="currentColor"><path fill-rule="evenodd" d="M2 0h4v4h4v3h14V4h4V0h4v5h-3v4h3v4h2v10h-4v3H4v-3H0V13h2V9h3V5H2zm4 13v7h7v-4H9v-3zm22 0h-3v3h-4v4h7z"/></svg>`
