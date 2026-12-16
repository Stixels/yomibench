const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)]
const cast = ['Ninja', 'Cowboy', 'Wizard', 'Robot', 'Mutant']
const { fights: F, profiles: P, history: H, records: R, ladder: L, images: I } = D
const repo = D.repo,
  base = 'https://stixels.github.io/yomibench/'
let root = '',
  referringBot = '',
  search = ''
const browser = typeof document !== 'undefined'
const released = Object.values(D.listings).some(Boolean)
const pages = {
  home: 'Home',
  latest: 'Latest model',
  replays: 'Replays',
  training: 'Training',
  arena: 'Arena',
  build: 'Build a bot',
  play: released ? 'Get mod' : 'Mod preview',
  records: 'Record book',
  method: 'How it works',
  setup: 'Setup',
  train: 'Train',
  submit: 'Submit',
  bot: 'Profile',
  watch: 'Replay',
}
const A = D.arena
const latestNumber = Math.max(...D.published)
const latest = 'g' + latestNumber
const latestCard = P[latest] || { tiles: [] }
const games = D.summary['self-play games trained on']
const modelStat = (key) => latestCard.tiles.find((t) => t[0] === key)?.[1] || '—'
const groups = { training: ['training', 'records', 'method'], build: ['build', 'setup', 'train', 'submit'] }
const list = F.map((_, i) => i),
  ranked = list.filter((i) => !F[i].arena).concat(list.filter((i) => F[i].arena))
let route = 'home',
  arg = '',
  selected = 1,
  gen = H.length,
  tier = 4,
  edition = 0,
  mode = 0,
  count = 12,
  queue = [],
  filters = {}
const esc = (str) =>
  String(str)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
function url(path) {
  const target = pagePath(path)
  return browser && location.protocol === 'file:' ? target.replace(/\/(?=[?#]|$)/, '/index.html') : target
}
function pagePath(path) {
  const [section, kind, id, op] = path.split('/')
  if (path === 'latest') return pagePath('bot/' + latest)
  if (section === 'bot') return root + 'bots/' + encodeURIComponent(kind) + '/'
  if (section === 'watch') {
    const query =
      route === 'bot'
        ? new URLSearchParams({ from: arg }).toString()
        : ['watch', 'replays'].includes(route)
          ? search
          : ''
    return root + 'replays/' + F[kind].slug + '/' + (query ? '?' + query : '')
  }
  if (section === 'play' && kind === 'style')
    return root + 'play/?style=' + encodeURIComponent(cast[id] || cast[1]) + '#style-preview'
  if (section === 'replays') {
    const options =
      kind === 'pair'
        ? { bot: L[id][0], rival: L[op][0], type: 'arena', spec: A.spec }
        : kind === 'bot'
          ? { bot: id }
          : kind === 'arena'
            ? { type: 'arena', spec: A.spec }
            : kind != null
              ? { fighter: cast[kind] }
              : {}
    const query =
      kind == null && route === 'watch' && !referringBot ? search : new URLSearchParams(options).toString()
    return root + 'replays/' + (query ? '?' + query : '')
  }
  if (!Object.hasOwn(D.paths, path)) throw new Error('Unknown page ' + path)
  return root + D.paths[path].slice(1)
}
const a = (path, s = pages[path], cls = '') => `<a class="${cls}" href="${esc(url(path))}">${s}</a>`
const go = (path, s = pages[path]) => a(path, s + ' ' + icon('next', 17), 'link')
const ext = (url, s) =>
  `<a class="link" href="${url}" target="_blank" rel="noopener">${s} ${icon('out', 16)}</a>`
const cta = (path, s = pages[path], ico = 'next', cls = 'primary') =>
  a(path, `${icon(ico, 18)} ${s}`, 'btn ' + cls)
const tag = (s) => `<div class="tag">${s}</div>`
const title = (s, t = '') => `<div class="section"><h2>${s}</h2>${t}</div>`
const tabs = (arr, val, key) =>
  `<div class="tabs">${arr.map((s, i) => `<button aria-pressed="${i === val}" data-${key}="${i}">${s}</button>`).join('')}</div>`
const nums = (items) =>
  `<div class="numbers">${items.map(([l, v, n]) => `<div><small>${esc(l)}</small><b>${esc(v)}</b>${n ? `<p>${esc(n)}</p>` : ''}</div>`).join('')}</div>`
const img = (i, cl = 'portrait') => `<div class="${cl}" style="--pos:${i * 25}%" aria-hidden="true"></div>`
const section = () =>
  route === 'bot' && arg === latest
    ? 'latest'
    : Object.keys(groups).find((g) => groups[g].includes(route)) ||
      (route === 'watch' ? 'replays' : route === 'bot' ? (/^g\d+$/.test(arg) ? 'training' : 'arena') : route)
const code = (s) => (s.match(/^g\d+$/) ? 'HustleBot ' + s : s)
const botLink = (s) => (Object.hasOwn(P, s) ? a('bot/' + s, esc(s)) : esc(s))
const hero = (l, h, p = '', index = 1) =>
  `<div class="heading"><div>${tag(l)}<h1>${h}</h1>${p ? `<p>${p}</p>` : ''}</div>${img(index, 'ghost')}</div>`
function frame() {
  const sec = section()
  const header = `<div class="wrap top">${a('home', bot + 'HustleBot', 'logo')}
 <nav aria-label="Main">${['replays', 'training', 'arena', 'build'].map((k) => a(k, k === 'build' ? 'Build<span class="wide"> a bot</span>' : pages[k], sec === k ? 'active' : '')).join('')}</nav>
 ${cta('play', pages.play, 'pad')}</div>`
  const footer = `<div class="wrap"><div>${a('home', bot + 'HustleBot', 'logo')}<p>An independent YomiBench project for<br>Your Only Move Is HUSTLE.</p></div>${[
    ['Explore', 'latest', 'replays', 'play'],
    ['HustleBot', 'training', 'records', 'method'],
    ['YomiBench', 'arena', 'build', 'submit'],
  ]
    .map(([s, ...ks]) => `<div><strong>${s}</strong>${ks.map((k) => a(k)).join('')}</div>`)
    .join(
      '',
    )}<div class="bottom">${ext(repo, 'GitHub')}${ext('https://store.steampowered.com/app/2212330/', 'Get the game')}<span>YomiBench · ${latest}</span></div><p class="credit">${esc(D.credits)}</p></div>`
  return [header, footer]
}
function subnav() {
  const k = section()
  return groups[k]
    ? `<div class="sub">${groups[k].map((p) => a(p, p === 'training' ? 'The climb' : p === 'build' ? 'Overview' : pages[p], p === route ? 'active' : '')).join('')}</div>`
    : ''
}
const poster = (i) => (F[i].poster ? root + 'media/' + F[i].poster : root + 'electric/assets/storm.webp')
const video = (i) => root + 'media/' + F[i].file
const matchup = (i) => F[i].sides.map((s) => esc(s[1])).join(' <i>vs</i> ')
function cards(ids) {
  return `<div class="cards">${ids
    .map((i) => {
      const x = F[i]
      return a(
        'watch/' + i,
        `<div class="still sx"><img loading="lazy" src="${poster(i)}" alt=""><span>${icon('play', 13)}${x.dur}</span></div><b>${matchup(i)}</b><p>${esc(x.focus)} · ${esc(x.slot)}${x.turns ? ' · ' + x.turns + ' turns' : ''}</p>`,
        'match',
      )
    })
    .join('')}</div>`
}
const latestFights = ranked.filter((i) => !F[i].arena && F[i].focus === latest)
const featured =
  latestFights.find(
    (i) =>
      F[i].sides
        .map((s) => s[1])
        .sort()
        .join('/') === 'Cowboy/Ninja',
  ) ??
  latestFights[0] ??
  ranked[0]
const trailerId = 'BUcF57OI3HA'
function homeBanner() {
  const brand = `${tag('Your Only Move Is HUSTLE')}<h1>Hustle<span>Bot</span></h1>`
  const total = games.replace('M', ' million')
  const src = 'https://www.youtube.com/watch?v=' + trailerId
  return `<section class="banner"><div class="wrap">
    <div class="brand">${brand}</div>
    <div class="trailer">
      <a class="poster" href="${src}">
        <span class="btn">${icon('play', 22)}Watch trailer <small>0:34</small></span>
      </a>
    </div>
    <div class="pitch">
      <p>A singleplayer AI opponent that learned to fight by playing ${total} games against itself.</p>
      <div class="row">${go('method', 'How it works')}${go('latest', 'Model card · ' + latest)}</div>
    </div>
  </div></section>`
}
function home() {
  const picks = [
    ...new Set(
      [
        featured,
        ...['Closest win', 'Best comeback', 'Worst loss'].map((slot) =>
          latestFights.find((i) => F[i].slot === slot),
        ),
      ]
        .filter((i) => i !== undefined)
        .concat(latestFights, ranked),
    ),
  ].slice(0, 4)
  return `${homeBanner()}
 <div class="wrap home">
 <section>${title('Fight picks', go('replays/bot/' + latest, 'More from ' + latest))}${cards(picks)}</section>
 <section class="callout"><div>${tag('Latest model')}<h2>HustleBot ${latest}</h2><p>House rating <strong>${modelStat('House rating')}</strong> · Evaluation score <strong>${modelStat('Promotion test')}</strong></p>${go('latest', 'View model card')}</div><div>${H.length ? spark(H.length) : ''}${go('training', 'Explore training history')}</div></section>
 <section class="row promo">${bot}<div><h2>YomiBench Arena</h2><p>Compare community bots with HustleBot under the same rules.</p></div>${cta('arena', 'See standings')}</section></div>`
}
function stylePreview() {
  const name = cast[selected]
  return `<div class="look"><div>${tag('In-game style')}<h2>Electric Aura</h2><p>HustleBot wears white with a navy outline, electric-blue accents and cyan and gold hit sparks. You can keep your own style.</p>${tabs(cast, selected, 'cast')}</div>
 <figure aria-live="polite"><div class="capture"><img src="${root + I['cast_V2_' + name]}" alt="In-game capture of ${name} wearing Electric Aura"></div><figcaption>${name} · ${released ? "Electric Aura" : "Mod preview"}</figcaption></figure></div>`
}
const shareButton = (label) =>
  `<button type="button" class="link" data-share>${icon('copy', 16)}<span aria-live="polite">${label}</span></button>`
const filterKeys = ['fighter', 'opp', 'bot', 'rival', 'type', 'slot', 'result', 'spec']
const options = () => ({
  fighter: cast,
  opp: cast,
  bot: [...new Set(F.flatMap((x) => x.sides.map((s) => s[0])))],
  rival: [...new Set(F.flatMap((x) => x.sides.map((s) => s[0])))],
  type: ['house', 'arena'],
  slot: [...new Set(F.map((x) => x.slot))],
  result: ['win', 'loss', 'draw'],
  spec: [...new Set(F.filter((x) => x.arena && x.spec).map((x) => x.spec))],
})
function replays() {
  const vals = options()
  const opts = (key, label, any, labels = {}) =>
    `<label>${label}<select data-filter="${key}"><option value="">${any}</option>${vals[key].map((v) => `<option value="${esc(v)}">${esc(labels[v] || v)}</option>`).join('')}</select></label>`
  return (
    hero(
      'Watch · ' + F.length + ' matches',
      'Replays',
      'Results follow your selected bot or fighter. For mirrors, choose a bot to pick a side.',
      0,
    ) +
    `<div class="filters">
 ${opts('fighter', 'Fighter', 'Any fighter')}${opts('opp', 'Opponent', 'Any opponent')}
 ${opts('bot', 'Bot', 'All bots')}${opts('rival', 'Rival bot', 'Any rival')}
 ${opts('type', 'Collection', 'All matches', { house: 'HustleBot', arena: 'Arena' })}
 ${opts('slot', 'Highlight', 'All highlights')}
 ${opts('result', 'Result', 'Any result', { win: 'Win', loss: 'Loss', draw: 'Draw' })}
 ${opts('spec', 'Arena version', 'All versions', Object.fromEntries([A, ...D.pastArenas].map((a) => [a.spec, a.era + ' · ' + a.game])))}
 <button class="link" data-reset>Reset</button>${shareButton('Share filters')}</div><div id="results">${results()}</div>`
  )
}
function winner(x) {
  if (!['win', 'loss'].includes(x.result)) return null
  return x.sides.find((s) => (s[0] === x.focus) === (x.result === 'win'))
}
function filtered() {
  const { fighter, opp, bot, type, slot, rival, result, spec } = filters
  return ranked.filter((i) => {
    const x = F[i]
    if ((slot && x.slot !== slot) || (type && (type === 'arena') !== x.arena) || (spec && spec !== x.spec))
      return false
    return x.sides.some(([b, f], j) => {
      if (
        (fighter && fighter !== f) ||
        (bot && bot !== b) ||
        (opp && opp !== x.sides[1 - j][1]) ||
        (rival && rival !== x.sides[1 - j][0])
      )
        return false
      if (!result) return true
      const id = bot || rival || ((fighter || opp) && x.sides[0][1] !== x.sides[1][1]) ? b : x.focus
      const win = winner(x)
      return (win ? (win[0] === id ? 'win' : 'loss') : x.result) === result
    })
  })
}
function results() {
  queue = filtered()
  return `<div class="section"><h3 aria-live="polite">${queue.length} ${queue.length === 1 ? 'match' : 'matches'}</h3>${queue.length ? `<button class="link" data-random>${icon('shuffle')} Shuffle play</button>` : ''}</div>${queue.length ? cards(queue.slice(0, count)) : '<p class="empty">No fights match those filters. Try another pairing or reset the filters.</p>'}${count < queue.length ? '<button class="btn outline more" data-more>Load more +</button>' : ''}`
}
function relatedTo(i) {
  const x = F[i]
  const related = queue.includes(i)
    ? queue
    : ranked.filter(
        (y) => x.arena === F[y].arena && x.spec === F[y].spec && F[y].sides.some((s) => s[0] === x.focus),
      )
  const start = related.indexOf(i)
  return [...related.slice(start + 1), ...related.slice(0, start)].slice(0, 4)
}
function backLink() {
  return referringBot
    ? a('bot/' + referringBot, '← ' + code(referringBot))
    : a('replays', search ? '← Filtered replays' : '← Replay library')
}
function watch(i) {
  const x = F[i],
    next = relatedTo(i),
    won = winner(x)
  const result = won
    ? code(won[0]) + ' won as ' + won[1]
    : x.result === 'draw'
      ? 'Draw'
      : 'Result unavailable'
  return `<div class="back"><span id="return">${backLink()}</span><span>${x.arena ? 'Arena' : 'Evaluation match'} · ${x.dur}</span></div>
 <section class="viewer"><div class="video"><video muted playsinline controls preload="metadata" aria-label="${esc(x.sides.map((s) => s.join(' as ')).join(' versus '))}" poster="${poster(i)}" src="${video(i)}"></video></div>
 <div class="bill">${tag(x.turns ? x.turns + ' turns' : 'Bot replay')}<h1>${matchup(i)}</h1>
 ${x.sides.map(([b, f], j) => `<div class="corner"><small>P${j + 1} · ${j ? 'Right' : 'Left'}</small><div><b>${esc(f)}</b> ${botLink(b)}</div></div>`).join('')}
 <details><summary>Reveal result</summary><strong>${esc(result)}</strong><p>${esc(x.focus)} · ${esc(x.moment)}</p></details>
 <div id="next">${next.length ? cta('watch/' + next[0], 'Next fight') : ''}</div>
 <div class="source">${shareButton('Share match')}${ext(video(i), 'Open video')}</div></div></section>
 <p class="note">Archived match in its original colors. ${a('play/style/' + cast.indexOf(x.sides[0][1]), 'See the mod’s Electric Aura style →', 'link')}</p>
 <div id="up-next">${next.length ? title('Up next', go('replays', 'Browse all')) + cards(next) : ''}</div>`
}
function spark(n) {
  const floor = Math.min(-800, ...H.map((p) => p[2])),
    ceil = Math.max(1250, ...H.map((p) => p[3]))
  const x = (i) => 10 + (i * 580) / Math.max(1, H.length - 1),
    y = (v) => 12 + (238 * (ceil - v)) / (ceil - floor),
    line = (j) => H.map((p, i) => [x(i), y(p[j])].join(','))
  return `<svg class="spark" role="img" aria-label="House rating across ${H.length} checkpoints" viewBox="0 0 600 276">${[0, 500, 1000].map((v) => `<path d="M10 ${y(v)}h580" stroke="currentColor" stroke-opacity=".23" stroke-dasharray="4 5"/><text x="10" y="${y(v) - 6}">${v}</text>`).join('')}
 <polygon fill="var(--a)" opacity=".15" points="${line(2).concat(line(3).reverse()).join(' ')}"/>
 <polyline points="${line(1).join(' ')}" fill="none" stroke="var(--a)" stroke-width="4"/>
 ${H.map((p, i) => `<circle cx="${x(i)}" cy="${y(p[1])}" r="3.5" fill="var(--a)"/>`).join('')}
 <path d="M${x(n - 1)} 10V257" stroke="currentColor" stroke-dasharray="3 3"/><circle cx="${x(n - 1)}" cy="${y(H[n - 1][1])}" r="8" fill="#ffce45" stroke="var(--bg)" stroke-width="3"/>
 ${Array.from(new Set([1, Math.ceil(H.length / 3), Math.floor((H.length * 2) / 3), H.length]))
   .map((v) => `<text x="${v === H.length ? 560 : x(v - 1)}" y="273">g${H[v - 1][0]}</text>`)
   .join('')}</svg>`
}
function graph() {
  const [n, v, lo, hi, era] = H[gen - 1]
  $('#chart').innerHTML = spark(gen)
  $('#readout').innerHTML =
    `${tag(n === latestNumber ? 'Champion' : 'Checkpoint')}<h2>g${n}</h2><b>${v.toLocaleString('en-US')} house rating</b><p>95% interval &nbsp; ${lo} to ${hi}<br>${era}</p>${go('bot/g' + n, 'View model card')}`
  $('#slider').value = gen
  $('#slider').setAttribute('aria-valuetext', 'g' + n + ' rating ' + v)
}
// Each competition has its own rating scale. Include the entire interval and the zero reference.
function ratingBar(rows) {
  const vals = rows.flat().filter(Number.isFinite)
  const min = Math.min(0, ...vals),
    max = Math.max(0, ...vals)
  const pos = (x) => (2 + (96 * (x - min)) / (max - min || 1)).toFixed(2) + '%'
  return ([v, lo, hi]) =>
    v == null
      ? '<span class="unrated">Unrated</span>'
      : `<div class="rating"><strong>${v}</strong>
 <div class="track" title="Rating ${v} · 95% interval ${lo} to ${hi}" aria-hidden="true" style="--at:${pos(v)};--lo:${pos(lo)};--hi:${pos(hi)};--zero:${pos(0)}"><i></i><b></b></div></div>`
}
const keyBar = '<div class="bar-key"><span>Rating</span><span>95% interval</span></div>'
function training() {
  const bar = ratingBar(H.map((r) => r.slice(1, 4)))
  return (
    hero(
      'HustleBot · Training history',
      'The climb',
      'Each new champion had to beat the one before it in an evaluation match.',
      3,
    ) +
    nums([
      ['Latest model', latest],
      ['Self-play games', games],
      ['Promotions', D.summary.promotions],
      ['Test games', D.summary['promotion-test games']],
    ]) +
    `<section class="chart"><div><div id="chart"></div><input id="slider" type="range" min="1" max="${H.length}" aria-label="Select checkpoint"><small>Drag or use the arrow keys to explore checkpoints</small></div><div id="readout" aria-live="polite"></div></section>
 <details><summary>How to read the chart</summary><p>House ratings use a Bradley–Terry fit with g3 at zero. Each evaluation match contributes its overall AIVAT-adjusted score (adjusting for luck in the sampled games) when available (g26 onward), or its raw score otherwise.</p><p>The Evaluation column gives each fighter equal weight when all five AIVAT scores are available. The band shows 95% bootstrap intervals using the reported standard error for AIVAT matches.</p><p>Selecting winning checkpoints can exaggerate progress. Changes to the rules also make comparisons across eras less reliable. Arena ratings are separate.</p></details>
 ${title('Checkpoints', go('records', 'Record book'))}
 ${keyBar}<div class="scroll"><table class="ratings"><thead><tr><th>Bot</th><th>House rating</th><th>95% interval</th><th>Evaluation</th><th>Era</th></tr></thead><tbody>${H.slice()
   .reverse()
   .map(
     ([n, v, l, h, e]) =>
       `<tr><th>${botLink('g' + n)}</th><td class="scale">${bar([v, l, h])}</td><td>${l} to ${h}</td><td>${P['g' + n]?.tiles.find((t) => t[0] === 'Promotion test')?.[1] || '—'}</td><td>${e}</td></tr>`,
   )
   .join('')}</tbody></table></div>`
  )
}
function records() {
  return (
    hero(
      'Training history',
      'Record book',
      'Watch the quickest knockouts and biggest comebacks, or explore milestones from training.',
      4,
    ) +
    [...new Set(R.map((x) => x[0]))]
      .map(
        (k) =>
          title(k) +
          `<div class="records">${R.filter((x) => x[0] === k)
            .map(([, label, val, who, info, i]) => {
              const path = i !== null ? 'watch/' + i : 'bot/' + who.split(' ').pop()
              return a(
                path,
                `<small>${label}</small><strong>${val}</strong><b>${who}</b><p>${info}</p>${icon(i !== null ? 'play' : 'next', 19)}`,
              )
            })
            .join('')}</div>`,
      )
      .join('')
  )
}
// A transition applies only to the published game build it was announced for.
const nextGame = A.game === '1.10.0' ? '1.11.1' : null
function versionGuide() {
  const rated = `${A.era} · Game ${A.game}`
  if (!nextGame) return `<p class="version-current">${rated} · ${A.tag}</p>`
  return `<details class="versions"><summary><span>${rated}</span><span>${icon('next', 15)} Next · ${nextGame}</span></summary>
 <p>The current entries will finish on ${A.game}. Then ${nextGame} gets a fresh ladder. You’ll find the ${A.game} standings and head-to-head scores in Arena history.</p>
 <p>Already on ${nextGame}? Try the toy engine while you wait for the new evaluation rules.</p>
 <div class="row">${go('arena/history', 'Arena history')}${ext(repo + '/blob/main/arena/spec.json', 'Current rules')}</div></details>`
}
function agentGuide() {
  const prompt = `Help me build a bot for the YomiBench Arena in Your Only Move Is HUSTLE.
Repository — ${repo}
Entry guide — ${base}enter/

1. Read the live entry guide, README.md, docs/SETUP.md, docs/TRAINING.md, docs/SUBMIT.md and arena/spec.json. This guide covers ${A.era}, tag ${A.tag}, Steam game ${A.game} and candidate set ${A.candidates}. If the rules have changed, explain the differences and follow the current rules.${nextGame ? ` Current entries finish on ${A.game} before the switch to ${nextGame}. Check for the new evaluation tag before using ${nextGame}.` : ''}

2. Check my OS, Git, Python 3.11+, uv and Steam installation. Explain what’s missing. If the game is missing or its build differs from the rated version, offer the toy engine for a setup check. Leave my Steam install unchanged and wait for a matching build before training on the game. Keep all play offline.

3. Clone the Arena tag into a fresh folder. Change directories in a separate command. Install with uv sync --extra train --extra test and run uv run pytest -q. Report failures and skipped game tests.

4. Compare training from scratch with starting from the latest public weights (g${A.starter} in this guide). Estimate CPU, memory, disk and time for one cycle on this machine. Show me the command, output folder and how to stop and resume. Wait for my approval before training. For ${A.tag}, start with --cycles 1 and --candidate-set ${A.candidates}.

5. Check best.json for a promoted model. If there is none, explain the result and ask before running more cycles. Never submit unchanged starter weights. Run tools/validate_submission.py on my trained network with my chosen bot name. Show me the results and where to find the file.

Keep my files local. Explain what becomes public and leave Hugging Face sign-in and submission to me. Never ask for credentials or upload anything.`
  return `<section class="agent"><div class="agent-top">${bot}<div><h3>Build with a coding agent</h3><p>Copy this into your assistant to check setup and plan a first run.</p></div>
 <button type="button" class="btn" data-copy="agent-prompt">${icon('copy', 16)}<span aria-live="polite">Copy prompt</span></button></div>
 <details><summary><span>Read the prompt</span><small>${A.tag}</small></summary>
 <pre tabindex="0" id="agent-prompt">${esc(prompt)}</pre><p role="status"></p></details></section>`
}
function archivedRecords(v) {
  const ids = list.filter((i) => v.replays.includes(F[i].file))
  return (
    title('Bot records') +
    Object.entries(v.records)
      .map(([id, rec]) => {
        const score =
          rec.wins == null
            ? rec.points + ' points'
            : `${rec.wins} wins · ${rec.draws} draws · ${rec.losses} losses`
        const fights = ids.filter((i) => F[i].sides.some((s) => s[0] === id))
        const pairs = Object.entries(rec.matchups)
        return `<details class="past-record"><summary>${esc(code(id))}<small>${rec.games} games</small></summary><p>${score}</p>
   ${pairs.length ? `<div class="scroll"><table><thead><tr><th>Matchup</th><th>Score</th><th>Games</th></tr></thead><tbody>${pairs.map(([name, [rate, n]]) => `<tr><th>${esc(name)}</th><td>${rate}%</td><td>${n}</td></tr>`).join('')}</tbody></table></div>` : ''}
   ${fights.length ? cards(fights) : ''}</details>`
      })
      .join('')
  )
}
function arenaHistory() {
  const past = D.pastArenas || []
  return (
    `<div class="back">${a('arena', '← Current standings')}</div>` +
    hero(
      'YomiBench · Arena',
      'Arena history',
      'Each evaluation version has its own standings. Ratings start fresh when the game changes.',
      3,
    ) +
    `<div class="versions-list">
 ${nextGame ? `<div class="version-next">${tag('Next')}<strong>Game ${nextGame}</strong><p>After the current entries finish on ${A.game}.</p></div>` : ''}
 <div>${tag('Current')}<strong>Game ${A.game}</strong>${go('arena', A.era + ' standings')}</div></div>
 ${past.map((v, i) => `<details class="archive" ${i === 0 ? 'open' : ''}><summary>${v.era} · Game ${v.game} · ${v.tag || 'Earlier rules'}</summary>${standings(v, v.ladder, true)}${archivedRecords(v)}</details>`).join('')}
 ${!past.length ? `<p class="note">The ${A.game} standings and head-to-head scores will stay here after the switch.</p>` : ''}`
  )
}
function arena() {
  if (arg === 'history') return arenaHistory()
  return (
    hero(
      A.era + ' · ' + (A.open ? 'Entries open' : 'Entries paused'),
      'The Arena',
      'Every bot gets the same search budget across 25 fighter pairings.',
      3,
    ) +
    `<div class="row">${cta('build', 'Build a bot')}${go('replays/arena', 'Arena replays')}${A.open ? go('submit', 'Submit') : ''}</div>
 ${versionGuide()}${agentGuide()}
 <section id="ladder">${standings(A, L, false)}</section>
 ${title('Arena replays', go('replays/arena', 'See all'))}<div class="arena-picks">${cards(A.picks)}</div>`
  )
}
function entryStyle(p, compact = false) {
  if (!p?.colors?.length) return ''
  const swatches = p.colors.map((c) => `<i style="background:${c}" title="${c}"></i>`).join('')
  return `<span class="entry-style" aria-label="Custom style">${swatches}${compact ? '' : 'Custom style'}</span>`
}
function entryName(id, name) {
  const credit = P[id]?.info?.split(' · entered ')[0]
  const author = credit?.startsWith('by ') ? `<small class="entry-author">${esc(credit)}</small>` : ''
  return a('bot/' + id, esc(name)) + author + entryStyle(P[id], true)
}
function standings(A, L, archived) {
  const rows = L.map(([, , v, ci]) =>
    v ? [Number(v), ...(ci ? ci.split(' to ').map(Number) : [+v, +v])] : [],
  )
  const bar = ratingBar(rows)
  const games = A.scores.flat().reduce((n, pair) => n + (pair?.[1] || 0), 0) / 2
  const anchor = L.find(([, , v, ci]) => v && ci === v + ' to ' + v)?.[0]
  return ` ${title('Standings', '<small>' + games.toLocaleString('en-US') + ' rated games</small>')}
 ${games ? keyBar : ''}<div class="scroll"><table class="ratings ladder"><thead><tr><th>#</th><th>Bot</th><th>Rating</th><th>95% interval</th><th>Score</th><th>Games</th></tr></thead><tbody>${L.map(([id, name, v, ci, s, g], j) => `<tr><td>${v ? j + 1 : '—'}</td><th>${archived ? esc(name) : entryName(id, name)}</th><td class="scale">${bar(rows[j])}</td><td class="${!v ? 'empty' : id === anchor ? 'anchor' : ''}">${!v ? '—' : id === anchor ? 'Rating anchor' : ci}</td><td>${s}</td><td>${g}</td></tr>`).join('')}</tbody></table></div>
 <p class="note">Rated on ${A.game} · ${A.tag || A.spec}. ${archived ? 'These results belong to this version only.' : go('arena/history', 'Arena history')}</p>
 ${
   games
     ? `${title('Head to head')}<p class="note">${archived ? 'Each row shows the bot’s share of points against each opponent.' : 'Select a score to watch the matchup.'}</p>
 <div class="scroll"><table class="hm"><thead><tr><th>Bot / opponent</th>${A.bots.map((b) => `<th>${archived ? esc(b) : botLink(b)}</th>`).join('')}</tr></thead><tbody>${A.scores
   .map(
     (row, j) =>
       `<tr><th>${archived ? esc(A.bots[j]) : botLink(A.bots[j])}</th>${row
         .map((pair, k) => {
           if (!pair) return '<td>—</td>'
           const [v, count] = pair,
             first = A.bots[j],
             second = A.bots[k]
           const label = `${v}%<small>${count} games</small>`
           const hasReplay =
             !archived &&
             F.some(
               (f) =>
                 f.arena &&
                 f.spec === A.spec &&
                 [first, second].every((id) => f.sides.some((s) => s[0] === id)),
             )
           return `<td class="hmc ${v > 50 ? 'pos' : 'neg'}" style="--k:${v}%">${hasReplay ? a('replays/pair/' + L.findIndex((x) => x[0] === first) + '/' + L.findIndex((x) => x[0] === second), label) : label}</td>`
         })
         .join('')}</tr>`,
   )
   .join('')}</tbody></table></div>
`
     : '<p class="note">The first rated games will appear here.</p>'
 }
 <details><summary>How ratings work</summary><p>${A.era} uses ranked rules${A.candidates ? ' and candidate set ' + A.candidates : ''}. Bots swap sides and play with the same search budget. A Bradley–Terry model estimates strength from head-to-head results${anchor ? ', with ' + anchor + ' as the rating anchor' : ''}. A win earns one point and a draw earns half a point.</p>${A.rulesRef || A.tag ? ext(repo + '/blob/' + (A.rulesRef || A.tag) + '/arena/spec.json', 'Full rules') : ''}</details>
`
}
function showcases(id, ids) {
  if (!ids.length) return ''
  const fighter = (i, own) => F[i].sides.find((s) => (s[0] === id) === own)[1]
  const byOpponent = ids.every((i) => fighter(i, true) === 'Cowboy')
  const rows = new Map()
  for (const i of ids) {
    const name = fighter(i, !byOpponent)
    if (!rows.has(name)) rows.set(name, [])
    rows.get(name).push(i)
  }
  const replay = (i) =>
    a(
      'watch/' + i,
      `${icon('play', 16)}<span><strong>${esc(F[i].slot)}</strong><span>${byOpponent ? 'Cowboy' : 'vs ' + esc(fighter(i, false))}${F[i].turns ? ' · ' + F[i].turns + ' turns' : ''}</span></span><time>${F[i].dur}</time>`,
      'bout',
    )
  return (
    title('More showcase matches', `<small>${ids.length} fights</small>`) +
    `<div class="bouts">${[...rows].map(([name, fights]) => `<div class="pair"><div>${img(cast.indexOf(name))}<b>${byOpponent ? 'vs ' : ''}${esc(name)}</b></div>${fights.map(replay).join('')}</div>`).join('')}</div>`
  )
}
function profile(id) {
  const p = P[id],
    g = /^g\d+$/.test(id),
    n = +id.slice(1)
  const appearances = ranked.filter((i) => F[i].sides.some((s) => s[0] === id))
  const own = appearances.filter((i) => !F[i].arena && F[i].focus === id)
  const highlights = p.featured.filter((i) => own.includes(i))
  const other = own.filter((i) => !highlights.includes(i))
  const arenaIds = appearances.filter((i) => F[i].arena && F[i].spec === A.spec)
  const rivals = appearances.filter((i) => !F[i].arena && F[i].focus !== id)
  const ids = [...highlights, ...other, ...arenaIds, ...rivals]
  queue = ids
  const showcase = ids.length
    ? `<section id="showcase" tabindex="-1"><span id="in-action"></span>
 ${highlights.length ? title('Featured fights', go('replays/bot/' + id, 'All appearances')) + cards(highlights) : ''}
 ${showcases(id, other)}
 ${arenaIds.length ? title('Arena matches', go('replays/arena', 'See Arena')) + cards(arenaIds) : ''}
 ${rivals.length ? `<details class="rivals"><summary>As the opponent · ${rivals.length} fights</summary>${cards(rivals)}</details>` : ''}</section>`
    : ''
  const pos = H.findIndex((x) => x[0] === n)
  const step = (offset) =>
    g && H[pos + offset]
      ? a(
          'bot/g' + H[pos + offset][0],
          (offset < 0 ? '← ' : '') + 'g' + H[pos + offset][0] + (offset > 0 ? ' →' : ''),
        )
      : ''
  const tables = p.tables.map(
    ([l, sub, table]) =>
      title(l.replace('Record by character matchup (AIVAT)', 'Fighter matchups')) +
      `<p class="note">${esc(sub).replace('promotion test', 'evaluation match').replace('Hover a cell for its ± SE and game count.', 'Select a score for its standard error and game count.')}</p><div class="scroll">${table}</div><output class="cellinfo"></output>`,
  )
  const info =
    esc(p.info.split(' · release')[0]) + (p.info.includes('weights not public') ? ' · Weights private' : '')
  const intro = hero(
    id === latest ? 'Latest model card' : g ? 'Model card' : A.era + ' · Arena entry · ' + A.game,
    g ? `HustleBot <span>${id}</span>` : esc(id),
    info,
    g ? 1 : 3,
  )
  const actions = `<div class="row">${ids.length ? cta('watch/' + ids[0], 'Watch ' + esc(id), 'play') : ''}${ids.length ? `<button class=link data-showcase>${own.length ? 'Showcase · ' + own.length : 'Matches · ' + ids.length} ${icon('next', 17)}</button>` : go('training', 'Training history')}${shareButton('Share card')}${g && D.published.includes(n) ? ext(repo + '/releases/tag/gen-' + n, p.info.includes('release and weights') ? 'Release and weights' : 'Release details') : ''}</div>`
  return (
    `<div class="back">${a(g ? 'training' : 'arena', g ? '← Training history' : '← Standings')}<div>${step(-1)} &nbsp; ${step(1)}</div></div>` +
    intro +
    entryStyle(p) +
    (p.notes ? `<p class="note">${esc(p.notes)}</p>` : '') +
    nums(p.tiles.map(([l, ...rest]) => [l === 'Promotion test' ? 'Evaluation match' : l, ...rest])) +
    actions +
    (tables.shift() || '') +
    showcase +
    tables.join('')
  )
}
const levels = ['Beginner', 'Casual', 'Intermediate', 'Hard', 'HustleBot']
function controls() {
  if (edition && tier > 2) tier = 2
  const store = ['Steam Workshop', 'mod.io'][edition]
  const link = D.listings[store]
  return `<div class="editions">${['Steam Workshop', 'mod.io'].map((s, i) => `<button data-edition="${i}" aria-pressed="${i === edition}">${icon(i ? 'cube' : 'steam', 30)}<div><b>${s}</b><p>${i ? 'Built-in · 3 tiers' : 'Full engine · 5 tiers'}</p></div></button>`).join('')}</div>
 <p class="note">${edition ? 'Built-in mode supports Beginner through Intermediate. Planned for desktop and mobile, including macOS and Android.' : 'All five tiers on Windows, Linux and Steam Deck. If the bundled engine is unavailable, built-in mode supports the first three.'}</p>
 ${link ? `<div class="row"><a class="btn primary" href="${esc(link)}" target="_blank" rel="noopener">Open ${store} ${icon('out', 18)}</a></div>` : released ? `<p class="note">${store} is coming soon.</p>` : ''}
 <h3>Difficulty</h3><div class="tabs tiers">${levels.map((s, i) => `<button data-tier="${i}" aria-pressed="${i === tier}" ${edition && i > 2 ? 'disabled' : ''}>${s}</button>`).join('')}</div>
 <div class="mode"><div><b>${levels[tier]}</b><p>${tier !== 4 ? 'Quick replies on one low-priority thread.' : mode ? 'Light uses one thread for a quick search, then idles.' : 'Full keeps searching while you decide, using up to four threads.'}</p></div>${tier === 4 ? tabs(['Full', 'Light'], mode, 'mode') : ''}</div>`
}
function play() {
  edition = D.listings['mod.io'] && !D.listings['Steam Workshop'] ? 1 : 0
  return (
    hero(
      released ? 'Offline singleplayer' : 'Offline singleplayer · Coming soon',
      'You vs HustleBot',
      'Play any of the five base fighters against a self-taught opponent. Your move stays hidden until both sides lock in.',
      2,
    ) +
    `<div class="columns intro"><div><h2>Choose an edition</h2><p>Compare editions for Your Only Move Is HUSTLE 1.11.x.${released ? '' : ' Neither store listing is live yet.'}</p></div><div>${go('play/style', 'Preview Electric Aura')}</div></div>
 <div id="config">${controls()}</div>
 <section class="columns how"><div>${title('First match')}<ol><li>${released ? 'Install' : 'Once released, install'} HustleBot from your chosen store and enable mods.</li><li>Open <b>Singleplayer (HustleBot)</b> in the main menu.</li><li>Pick both fighters and the difficulty. Press <b>GO</b>.</li></ol></div><figure><img class="shot" src="${root + I.menu}" alt="HustleBot match setup with Ninja and Cowboy"><figcaption>${released ? "HustleBot" : "Mod preview"} · Character select</figcaption></figure></section>
 <section id="style-preview">${stylePreview()}</section>
 ${title('Before you play')}
 ${[
   [
     'Can it read my inputs?',
     'No. Both sides choose simultaneously. The bot knows when you lock in. It sees both moves only after the turn plays out.',
   ],
   [
     'What happens online?',
     'HustleBot is local and singleplayer only. It stays out of online matches, lobbies, spectating and replays.',
   ],
   [
     'Can I use my saved style?',
     'Yes. Pick your own style or a random style list. HustleBot wears Electric Aura, with no DLC required.',
   ],
   [
     'What if another mod conflicts?',
     'Use the list in the HustleBot panel to disable conflicting gameplay mods, then restart the game. Restore them from the same panel when you’re done.',
   ],
   [
     'Which rules apply?',
     'Ranked rules and clock. Each side has a 15-minute bank with at least 15 seconds per turn.',
   ],
 ]
   .map(([q, p]) => `<details><summary>${q}</summary><p>${p}</p></details>`)
   .join('')}
 <div class="row">${ext(repo + '/blob/main/docs/PLAYING.md', 'Full player guide')}${go('replays', 'Watch a match')}</div>`
  )
}
function build() {
  return (
    hero(
      'YomiBench · Developer guide',
      'Build a bot',
      'Train a small network to predict who will win from a game position. The Arena uses your predictions to choose moves.',
      3,
    ) +
    `${versionGuide()}${agentGuide()}<div class="steps">${[
      ['setup', 'Set up', 'Install ' + A.tag + ' and check that it finds your Steam copy of the game.'],
      ['train', 'Train locally', 'Run self-play, evaluate a candidate and choose a value net.'],
      [
        'submit',
        A.open ? 'Submit' : 'Entry status',
        A.open
          ? 'Sign in with Hugging Face and submit your network.'
          : 'Entries are paused. You can still validate a network locally.',
      ],
    ]
      .map(([k, l, p], i) => a(k, `<small>0${i + 1}</small><h2>${l}</h2><p>${p}</p>${icon('next', 22)}`))
      .join('')}</div>
 <div id="format">${title('What gets rated?')}</div><p>${A.era} rates your value network under the same search rules as every other entry. Use game ${A.game} and candidate set ${A.candidates}. A fighter style changes how your bot looks in replays.</p><p class="note">You can start from ${A.starter ? a('bot/g' + A.starter, 'g' + A.starter) : 'a public checkpoint'}, the latest public starter, or train from scratch. The Arena rejects unchanged house weights.</p>
 <div class="row">${cta('setup', 'Start setup')}${ext(repo, 'Source code')}</div>`
  )
}
function doc() {
  const idx = ['method', 'setup', 'train'].indexOf(route)
  return (
    hero(
      idx === 0 ? 'HustleBot · Method' : 'YomiBench · Developer guide',
      ['How it learns', 'Setup', 'Training a bot'][idx],
      '',
      [2, 1, 0][idx],
    ) +
    `${idx === 0 ? '' : versionGuide()}<div class="guide"><aside></aside>${D.docs[route]}</div><div class="row">${[go('records'), go('train', 'Train a bot'), go('submit', A.open ? 'Check your entry' : 'Entry status')][idx]}</div>`
  )
}

function view(path) {
  ;[route, arg = ''] = path.split('/')
  queue = []
}
function renderPages(pagesToBuild) {
  const output = {}
  for (const [key, prefix] of Object.entries(pagesToBuild)) {
    root = prefix
    view(key)
    const [header, footer] = frame()
    const render = {
      home,
      play,
      arena,
      training,
      build,
      replays,
      records,
      setup: doc,
      train: doc,
      method: doc,
      submit: () => '',
      missing: () =>
        hero('404', 'Page not found', 'This link may be out of date. Pick a match or check the latest standings.') +
        `<div class="row">${cta('replays', 'Browse replays', 'play')}${go('arena', 'Arena standings')}${go('latest', 'Latest model')}</div>`,
      bot: () => profile(arg),
      watch: () => watch(+arg),
    }
    const body = render[route]()
    output[key] = [
      header,
      route === 'home' ? body : `<div class="wrap inner">${subnav()}${body}</div>`,
      footer,
    ]
  }
  process.stdout.write(JSON.stringify(output))
}
function readQuery() {
  const params = new URLSearchParams(location.search),
    allowed = options()
  filters = {}
  for (const k of filterKeys) if (allowed[k].includes(params.get(k))) filters[k] = params.get(k)
  count = Math.min(Math.max(12, F.length), Math.max(12, parseInt(params.get('limit'), 10) || 12))
  const from = params.get('from')
  if (from && Object.hasOwn(P, from)) referringBot = from
}
function refreshResults() {
  const params = new URLSearchParams(filters)
  if (count > 12) params.set('limit', count)
  search = params.toString()
  const current = new URL(location.href)
  current.search = search
  if (current.protocol !== 'file:') history.replaceState(null, '', current)
  for (const input of $$('[data-filter]')) input.value = filters[input.dataset.filter] || ''
  $('#results').innerHTML = results()
}
function init() {
  root = document.body.dataset.root
  view(document.body.dataset.view)
  const posterLink = $('.trailer .poster')
  // Local file previews lack the HTTP referrer YouTube requires. Keep the direct link there.
  if (posterLink && location.protocol !== 'file:') {
    posterLink.onclick = (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
      event.preventDefault()
      const player = document.createElement('iframe')
      player.title = 'HustleBot mod trailer'
      player.allow = 'autoplay; encrypted-media; picture-in-picture'
      player.allowFullscreen = true
      player.referrerPolicy = 'strict-origin-when-cross-origin'
      player.src = `https://www.youtube-nocookie.com/embed/${trailerId}?autoplay=1&playsinline=1&rel=0`
      posterLink.replaceWith(player)
      player.insertAdjacentHTML('afterend', ext(posterLink.href, 'Watch on YouTube'))
      player.focus({ preventScroll: true })
    }
  }
  if (route === 'training') {
    graph()
    $('#slider').oninput = (e) => {
      gen = +e.target.value
      graph()
    }
    $('#chart').onclick = (e) => {
      const r = $('#chart').getBoundingClientRect()
      gen = Math.max(1, Math.min(H.length, Math.round(((e.clientX - r.left) / r.width) * (H.length - 1) + 1)))
      graph()
    }
  }
  if (route === 'play') {
    edition = D.listings['mod.io'] && !D.listings['Steam Workshop'] ? 1 : 0
    const i = cast.indexOf(new URLSearchParams(location.search).get('style'))
    if (i >= 0) {
      selected = i
      $('#style-preview').innerHTML = stylePreview()
    }
  }
  if (route === 'home' && location.hash === '#ladder') location.replace(url('arena') + '#ladder')
  if (route === 'replays') {
    const legacy = F.findIndex((x) => x.legacy === location.hash.slice(1))
    if (legacy >= 0) {
      location.replace(url('watch/' + legacy))
      return
    }
    readQuery()
    refreshResults()
  }
  if (route === 'watch') {
    readQuery()
    const i = +arg
    if (referringBot && !F[i].sides.some((s) => s[0] === referringBot)) referringBot = ''
    if (referringBot) {
      search = new URLSearchParams({ from: referringBot }).toString()
      queue = ranked.filter((y) => F[y].sides.some((s) => s[0] === referringBot))
    } else if (Object.keys(filters).length) {
      const params = new URLSearchParams(filters)
      if (count > 12) params.set('limit', count)
      search = params.toString()
      queue = filtered()
    }
    if (search) {
      const next = relatedTo(i)
      $('#return').innerHTML = backLink()
      $('#next').innerHTML = next.length ? cta('watch/' + next[0], 'Next fight') : ''
      $('#up-next').innerHTML = next.length
        ? title('Up next', go('replays', 'Back to list')) + cards(next)
        : ''
    }
    const video = $('video')
    const unavailable = () => {
      if (!$('.source p'))
        $('.source').insertAdjacentHTML('afterbegin', '<p>Playback failed. Try the direct video link.</p>')
    }
    video.onerror = unavailable
    if (video.error) unavailable()
    else if (!matchMedia('(prefers-reduced-motion: reduce)').matches) video.play().catch(() => {})
  }
  if ($('.guide aside')) {
    $('aside').innerHTML = $$('.doc h2')
      .map((h, i) => `<button data-jump="${i}">${esc(h.textContent)}</button>`)
      .join('')
    $$('.doc pre').forEach((pre) =>
      pre.insertAdjacentHTML('beforebegin', '<button class="copy" data-copy>Copy</button>'),
    )
  }
  if (location.hash === '#in-action') $('#showcase')?.scrollIntoView()
}
async function share(b) {
  const link = route === 'replays' ? new URL(url('replays'), location.href) : new URL(location.href)
  if (route === 'replays') link.search = search
  else {
    link.search = ''
    link.hash = ''
  }
  const canonical = $('link[rel=canonical]')?.href
  const shareURL = link.protocol === 'file:' && canonical ? canonical + link.search : link.href
  const label = b.querySelector('span')
  const original = label.textContent
  try {
    if (navigator.share) {
      await navigator.share({ url: shareURL, title: document.title })
      return
    }
    await navigator.clipboard.writeText(shareURL)
    label.textContent = 'Copied'
    setTimeout(() => (label.textContent = original), 1800)
  } catch (error) {
    if (error.name !== 'AbortError') window.prompt('Copy link', shareURL)
  }
}
if (browser) {
  document.addEventListener('change', (e) => {
    const key = e.target.dataset.filter
    if (!key) return
    if (e.target.value) filters[key] = e.target.value
    else delete filters[key]
    if (key === 'spec' && filters.spec) filters.type = 'arena'
    if (key === 'type' && filters.type !== 'arena') delete filters.spec
    count = 12
    refreshResults()
  })
  document.addEventListener('click', async (e) => {
    const b = e.target.closest('button')
    if (!b) return
    const d = b.dataset
    if ('share' in d) return share(b)
    if ('showcase' in d) {
      const s = $('#showcase')
      s.focus({ preventScroll: true })
      s.scrollIntoView()
      return
    }
    if ('cast' in d) {
      selected = +d.cast
      $('#style-preview').innerHTML = stylePreview()
      $$('[data-cast]')[selected].focus({ preventScroll: true })
    }
    if ('edition' in d || 'tier' in d || 'mode' in d) {
      const k = Object.keys(d)[0]
      if (k === 'edition') edition = +d.edition
      if (k === 'tier') tier = +d.tier
      if (k === 'mode') mode = +d.mode
      $('#config').innerHTML = controls()
      $('#config [data-' + k + '="' + d[k] + '"]').focus({ preventScroll: true })
    }
    if ('reset' in d) {
      count = 12
      filters = {}
      refreshResults()
    }
    if ('more' in d) {
      const first = count
      count += 12
      refreshResults()
      if (!e.detail) $$('.match')[first]?.focus()
    }
    if ('random' in d) location.assign(url('watch/' + queue[Math.floor(Math.random() * queue.length)]))
    if ('jump' in d) $$('.doc h2')[+d.jump].scrollIntoView()
    if ('copy' in d) {
      const pre = d.copy ? document.getElementById(d.copy) : b.nextElementSibling
      const label = b.querySelector('span') || b
      const status = pre.parentElement.querySelector('[role="status"]')
      if (status) status.textContent = ''
      try {
        await navigator.clipboard.writeText(pre.textContent)
        label.textContent = 'Copied'
      } catch {
        const details = pre.closest('details')
        if (details) details.open = true
        pre.focus()
        const r = new Range()
        r.selectNodeContents(pre)
        getSelection().removeAllRanges()
        getSelection().addRange(r)
        label.textContent = 'Selected'
        if (status)
          status.textContent = 'Copy the selected prompt with Ctrl+C, ⌘C or your device’s Copy command.'
      }
      clearTimeout(b.resetLabel)
      b.resetLabel = setTimeout(() => {
        label.textContent = d.copy ? 'Copy prompt' : 'Copy'
      }, 2500)
    }
  })
  function tip(e) {
    const el = e.target.closest('[data-tip]')
    if (el) {
      const out = el.closest('.scroll')?.nextElementSibling
      if (out?.matches('.cellinfo')) out.textContent = el.dataset.tip.replaceAll('\n', ' · ')
    }
  }
  ;['mouseover', 'focusin', 'click'].forEach((k) => document.addEventListener(k, tip))
  init()
}
