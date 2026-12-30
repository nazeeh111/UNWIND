'use strict';
(() => {
  const $ = (selector) => document.querySelector(selector);
  const main = $('#root'),
    sheet = $('#sheet'),
    notice = $('#status');
  const demoPrompts = {
    rethink: 'The discount was $63 off.',
    packing: 'We ordered 72 prints, not 96. Keep the negotiated percentage.',
    quote: 'I put 42 mugs instead of 24 on the quote. Keep the negotiated discount.',
    late: 'I corrected the attendance to 48. Don’t let a late assistant put 84 back.',
    kits: 'I entered 71 students instead of 17. I can’t remember the pack size.',
    passes: 'The pass column got scrambled. I can only ask one person.',
    roster: 'I sorted the email column by itself. Fix the roster and the copies the assistant made.',
    dinner: 'I typed 81 guests instead of 18 for Mom’s birthday',
    harbor: 'I mixed up the ferry pier',
    seating: 'I mistyped the guest count for dinner',
    moving: 'The assistant moved the key pickup a week too late',
  };
  const tour = Boolean(window.unwindTour);
  let shareHead,
    tables = [],
    suggestion,
    repairs = [],
    ws,
    page = 'search',
    tab = 'changes',
    plan,
    query = '',
    matches = [],
    fixing = false;
  let previousAnswers = [],
    activeReceipt,
    error = '',
    busy = false,
    timer,
    watching = false;
  const paths = {
    undo: 'M8 5 3 10l5 5M3 10h11a6 6 0 0 1 0 12h-3',
    search: 'M15.5 15.5 21 21M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
    arrow: 'M4 12h16m-6-6 6 6-6 6',
    right: 'm9 5 7 7-7 7',
    down: 'm5 9 7 7 7-7',
    left: 'm11 5-7 7 7 7M4 12h16',
    close: 'M5 5l14 14M19 5 5 19',
    folder: 'M3 6a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1Zm0 4h18',
    file: 'M6 3h8l5 5v13H6zM14 3v6h5M9 13h7m-7 4h5',
    sheet: 'M4 4h16v16H4zM4 9h16M4 14h16M10 9v11',
    note: 'M4 3h16v13l-5 5H4zM14 21v-6h6M8 8h8m-8 4h5',
    mail: 'M3 5h18v14H3zM3 6l9 7 9-7',
    cal: 'M3 6h18v15H3zM3 10h18M8 3v5m8-5v5M7 14h2m3 0h2m-7 3h2',
    box: 'M5 4h14v16H5zM9 8h6M9 12h6m-6 4h4',
    agent: 'M7 4H5v6l-2 2 2 2v6h2m10-16h2v6l2 2-2 2v6h-2M10 10h4m-4 4h4',
    time: 'M4 11a8.5 8.5 0 1 1 2 7M4 5v6h6m2-4v6l3 2',
    check: 'm4 12 5 5 11-11',
    alert: 'M12 3 2 20h20ZM12 9v5m0 3v.1',
    help: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 5 2.25c-1.3 1-2 1.2-2 2.75m0 3v.1',
    shield: 'M12 3 4 6v6q0 6 8 9 8-3 8-9V6zM8 12l3 3 5-6',
    plus: 'M12 4v16M4 12h16',
    menu: 'M3 6h18M3 12h18M3 18h18',
    receipt: 'M5 3v18l3-2 4 2 4-2 3 2V3zM9 8h6m-6 4h6m-6 4h3',
    save: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    external: 'M13 4h7v7m0-7L10 14M9 5H4v15h15v-5',
    path: 'M8 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0m12 2a2 2 0 1 1-4 0 2 2 0 1 1 4 0M6 7v10m0-3c0-4 12 0 12-5M8 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
    eye: 'M2 12Q12-3 22 12 12 27 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  };
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    );
  const icon = (k, c = '') =>
    `<svg class="glyph ${c}" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k] || paths.file}"/></svg>`;
  const mark = `<svg class="mark" viewBox="0 0 36 32" aria-hidden="true"><path d="M10 4 4 10l6 6M4 10h17a8 8 0 0 1 0 16H11M8 21h13a3 3 0 0 0 0-6h-6M15 5h6a13 13 0 0 1 13 13"/></svg>`;
  const fileIcon = (p, c = '') =>
    icon(
      { md: 'note', txt: 'note', csv: 'sheet', xlsx: 'sheet', json: 'agent', ics: 'cal', eml: 'mail' }[
        p.split('.').pop().toLowerCase()
      ] || 'file',
      c,
    );
  const value = (v, c = '') =>
    `<bdi class="value ${c}">${v == null ? 'Missing' : v === '' ? '(empty)' : esc(v)}</bdi>`;
  const date = (v) =>
    esc(
      new Date(v).toLocaleString(undefined, {
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
      }),
    );
  const count = (n, unit) => `${n.toLocaleString()} ${unit}${n === 1 ? '' : 's'}`;
  const button = (act, label, extra = '', cls = '', off = false) =>
    `<button type="button" data-act="${act}" data-val="${esc(extra)}" class="${cls}" ${off ? 'disabled' : ''}>${label}</button>`;
  const comp = (a, b, compact = false) =>
    `<span class="compare ${!compact && String(a).length + String(b).length > 35 ? 'long' : ''}">${value(a, 'was')}${icon('arrow')}<span class="sr">to</span>${value(b, 'to')}</span>`;
  const field = (c) => {
    const k = c.field.split('/').pop();
    if (c.path.toLowerCase().endsWith('.ics'))
      return (
        {
          LOCATION: 'Location',
          DESCRIPTION: 'Description',
          SUMMARY: 'Event',
          DTSTART: 'Starts',
          DTEND: 'Ends',
        }[k] || k
      );
    if (ws.kind === 'seating' && c.path === 'Budget.xlsx')
      return (
        {
          'sheet1!B2': 'Tablecloths',
          'sheet1!B3': 'Seats',
          'sheet1!B4': 'Menus',
          'sheet1!B5': 'Lanterns',
          'sheet1!B6': 'Rental total ($)',
        }[k] || k
      );
    if (ws.kind === 'kits' && c.path === 'Estimate.xlsx')
      return { 'sheet1!B2': 'Kits', 'sheet1!B3': 'Total ($)' }[k] || k;
    if (ws.kind === 'dinner' && c.path === 'Budget.xlsx')
      return (
        {
          'sheet1!B2': 'Catering ($)',
          'sheet1!B3': 'Tables',
          'sheet1!B4': 'Flowers ($)',
          'sheet1!B5': 'Cake ($)',
          'sheet1!B6': 'Total ($)',
        }[k] || k
      );
    return c.field.startsWith('/') ? c.field.slice(1) : c.field;
  };
  const pathLabel = (p) => `<bdi class="break">${esc(p)}</bdi>`;
  const panel = (inside, c = '') => `<section class="panel ${c}">${inside}</section>`;
  const title = (h, p = '', right = '') =>
    `<div class="pageTitle"><div class="fill"><h1 tabindex="-1">${esc(h)}</h1>${p ? `<p>${p}</p>` : ''}</div>${right}</div>`;
  const hint = (text) => `<div class="notice">${icon('alert')}<div class="fill">${text}</div></div>`;
  const blank = (h, p, action = '') => panel(`<h2>${h}</h2><p>${p}</p>${action}`, 'pad stack');
  function say(text) {
    clearTimeout(timer);
    notice.textContent = text;
    timer = setTimeout(() => (notice.textContent = ''), 3800);
  }
  async function rpc(cmd, args = {}) {
    const packet = { cmd, workspace: ws?.id || '', ...args };
    if (tour) return window.unwindTour(packet);
    const bridge = window.webkit?.messageHandlers?.unwind;
    if (!bridge) throw Error('Open the UNWIND app to use this interface.');
    const response = await bridge.postMessage(packet);
    if (!response.ok) throw Error(response.error || 'Could not finish this request.');
    return response.data;
  }
  function modal(html) {
    sheet.innerHTML = html;
    if (!sheet.open) sheet.showModal();
  }
  function close() {
    if (sheet.open) sheet.close();
    sheet.replaceChildren();
  }
  function dialog(h, body, controls) {
    modal(
      `<div class="stack spread"><h2 id="dialogTitle">${esc(h)}</h2>${body}<div class="dialogFoot">${button('close', 'Cancel')}${controls}</div></div>`,
    );
  }
  function fileScope() {
    return `<p class="pathname">${esc(ws.folder)}</p><p class="info">Only supported files directly inside this folder are included. Save and close them before applying. Synced copies and open apps may propagate changes on their own.</p>`;
  }
  function sidebar() {
    const nav = (act, i, label, v = '', active = false, tail = '') =>
      button(
        act,
        icon(i) + `<span class="truncate">${esc(label)}</span>` + tail,
        v,
        'nav' + (active ? ' active' : ''),
      );
    const list = ws.workspaces.filter((w) => !w.unavailable);
    const spaces = list
      .map((w) =>
        nav(
          w.locked ? 'unlock' : 'space',
          w.locked ? 'shield' : w.kind === 'home' ? 'folder' : 'box',
          w.name,
          w.id,
          w.id === ws.id,
          tour || w.kind === 'home' ? '' : '<small>Example</small>',
        ),
      )
      .join('');
    return `<aside class="sidebar" id="sidebar" aria-label="UNWIND navigation">
    <div class="row between"><div class="brand">${mark}UNWIND</div><button id="dismissMenu" data-act="menu" class="icon" aria-label="Close menu">${icon('close')}</button></div>
    <nav aria-label="Workspace tools">
      ${nav('search', 'search', tour ? 'Recovery preview' : 'Find a mistake', '', ['search', 'review'].includes(page))}
      ${nav('history', 'time', 'History', '', page === 'history')}
      ${nav('receipts', 'receipt', 'Recoveries', '', page === 'receipts' || page === 'done', `<small>${ws.receipts.length || ''}</small>`)}
    </nav>
    <nav aria-label="Folders"><div class="navLabel">${tour ? 'Explore examples' : 'Folders'}</div>${spaces}
    ${tour ? '' : button('connect', icon('plus') + 'Add a folder', '', 'add')}</nav>
    ${tour ? '' : `<nav aria-label="Try a fresh example"><div class="navLabel">Try a fresh example</div>${nav('demo', 'path', 'Studio quote', 'quote')}${nav('demo', 'sheet', 'Print studio', 'packing')}${nav('demo', 'undo', 'Changed my answer', 'rethink')}${nav('demo', 'path', 'Volunteer mix-up', 'roster')}${nav('demo', 'path', 'Trip passes', 'passes')}${nav('demo', 'path', 'Art club order', 'kits')}${nav('demo', 'agent', 'Late assistant', 'late')}${nav('demo', 'undo', 'Birthday dinner', 'dinner')}${nav('demo', 'undo', 'Moving day', 'moving')}${nav('demo', 'undo', 'AI seating plan', 'seating')}${nav('demo', 'undo', 'Ferry pickup', 'harbor')}</nav>`}
    <footer>${ws.protected ? nav('lock', 'shield', 'Lock history') : ''}${nav('help', 'help', 'How it works', '', page === 'help')}
      <p class="row">${icon('shield')}${tour ? 'Read-only tour' : ws.protected ? 'Encrypted history' : 'Stored on this Mac'}</p></footer></aside>`;
  }
  function bar() {
    return `<header class="bar"><div class="crumb"><button id="menu" class="icon" data-act="menu" aria-label="Navigation" aria-controls="sidebar">${icon('menu')}</button>
    ${icon('folder', 'narrowHide')}<b class="truncate" title="${esc(ws.folder)}">${esc(ws.name)}</b>
    ${ws.kind === 'home' ? '' : '<span class="pill">Example</span>'}
    <span class="subtle">${icon('right')}</span><span class="nowrap subtle">${count(ws.documents.length, 'file')}</span></div>
    <div class="row">${tour ? '<span class="pill">Read-only</span>' : `${button('reveal', icon('external') + '<span class="narrowHide">Show files</span><span class="sr"> in Finder</span>', '', 'plain sm')}${button('capture', icon('plus') + 'Save moment', '', 'sm', !!ws.pending)}`}</div></header>`;
  }
  function searchForm() {
    return `<form class="search" id="searchForm"><span class="narrowHide">${icon('search')}</span><label><span class="sr">Describe the mistake</span>
    <input type="search" id="query" name="query" autocomplete="off" value="${esc(query)}" maxlength="600" placeholder="Which change do you want to undo?"></label>
    <button type="submit" class="primary">Find<span class="narrowHide"> changes</span></button></form>`;
  }
  function mappingText(a) {
    return a.anchors
      .map((k) => (a.anchorMap?.[k] && a.anchorMap[k] !== k ? esc(k) + ' ↔ ' + esc(a.anchorMap[k]) : esc(k)))
      .join(', ');
  }
  function rosterCard(a, i) {
    return button(
      'align',
      `${icon('path')}<div class="stack tight fill"><h3>Reconstruct ${esc(a.column)} in ${esc(a.target)}</h3><small>Compare ${esc(a.anchors.join(' and '))} with ${esc(a.index)}. No earlier copy needed.</small></div>${icon('right')}`,
      i,
      'cellAction',
    );
  }
  function matchingScreen(p, done) {
    const a = p.alignment;
    const clue = `<h3>Using ${esc(a.index)}</h3><p>Match ${mappingText(a)} exactly when both files have a value. Each ${esc(a.column.toLowerCase())} can belong to only one row. ${a.ownerKey ? 'Use ' + esc(a.ownerKey) + ' to identify rows and ' + esc(a.indexKey) + ' to supply values.' : ''}</p>`;
    const basis = `<div class="stack tight info"><p>These results assume the two lists cover the same people and the matching columns are accurate. A blank gives no evidence.</p></div>`;
    if (a.conflict) {
      const x = a.conflict;
      return panel(
        `<h2>These files disagree</h2>${clue}<p>${count(x.rows.length, 'row')} together have just ${count(x.values.length, 'matching value')}. Check the names and clues before retrying.</p>
      <p>${esc(x.rows.join(', '))}</p><p>${esc(x.values.join(', ') || 'No compatible values')}</p>${basis}`,
        'pad stack',
      );
    }
    const rows = a.rows
      .map((r) => {
        const label = { change: 'Repair', held: 'Wait', open: 'Unknown', same: 'Keep' }[r.status];
        const tone = { change: 'blue', held: 'warm', open: 'warm', same: 'muted' }[r.status];
        const why =
          r.status === 'held'
            ? `${esc(r.waitFor)} still has this value. Replacing it here now would create a duplicate.`
            : r.status === 'open'
              ? `${r.possibilities} matches still fit. No choice has been made.`
              : a.answers['bind.' + r.id] !== undefined
                ? 'You chose this match.'
                : r.local > 1
                  ? `${r.local} records fit these clues in isolation. Only one fits the entire list.`
                  : 'One record fits all the available clues.';
        return `<details class="pairrow"><summary class="pairgrid">${icon('right', 'chev')}<bdi>${esc(r.name)}</bdi>
      <bdi class="was">${esc(r.old || 'Missing')}</bdi>${icon('arrow', 'pairarrow')}<bdi class="${tone}">${r.status === 'open' ? esc(r.possibilities) + ' possible' : esc(r.value)}</bdi>
      <small class="${tone}">${label}</small></summary>
      <div class="entries fine stack tight"><p>${why}</p>
      <p>${Object.entries(r.clues)
        .map(([k, v]) => esc(k) + ' · ' + esc(v || 'unspecified'))
        .join(' &nbsp; / &nbsp; ')}</p></div></details>`;
      })
      .join('');
    const summary = `<div class="pad stack"><div class="row between wrap"><h2>${esc(a.target)}</h2>
    <span class="pill">${a.arrangements == null ? 'Multiple arrangements' : a.arrangements === '1' ? 'One arrangement' : a.arrangements.length > 15 ? 'Many arrangements' : esc(a.arrangements) + ' arrangements'}</span></div>
    <div class="projection">
      <div><b>${a.known} of ${a.rows.length}</b><small>Owners identified</small></div>
      <div><b>${a.released}</b><small>Rows ready to change</small></div>
      <div><b>${a.held}</b><small>Waiting to avoid duplicates</small></div>
    </div>
    <div class="stack tight info">${clue}</div>
    ${a.held ? hint(`<strong>${a.held === 1 ? 'One known match has to wait.' : 'Some known matches have to wait.'}</strong> A value is still in use on an unresolved row. ${a.released ? 'You can repair the other ready rows separately.' : 'No row can move yet.'}`) : ''}
    ${a.partial && a.unresolved ? hint(`Partial recovery · ${a.unresolved + a.held} rows will stay as they are. Check them before using this list.`) : ''}
  </div>`;
    const list = `<div class="pairgrid pairhead"><span></span><span>Record</span><span>On disk</span><span></span><span>Reconstructed</span><span>Action</span></div>
    <div class="pairs sections">${rows}</div>`;
    const explain = `<details class="info"><summary class="row">${icon('right', 'chev')}How the matching works</summary>
    <div class="pad stack">${basis}
    <p>${a.candidateEdges} pairings pass the local checks. ${a.supportEdges} can occur in at least one complete list. Changes must also leave all values unique if you stop here.</p>
    <p>Only paired mentions of a record and its misplaced value can follow the change. Review each suggestion. Names alone cannot prove why a copy exists.</p>
    ${a.unpaired.map((item) => `<small>Left for review · ${esc(item.path)} · ${esc(item.field)}</small>`).join('')}</div></details>`;
    return panel(summary + list + explain, 'hero reconstruction');
  }
  function alignChoices(p, done) {
    const a = p.alignment;
    if (a.conflict) return '';
    const included = a.links.filter((c) => c.include).length;
    const deferred = a.deferred || [];
    const skipped = [...deferred.map((c) => ({ ...c, reason: 'Excluded from this repair' })), ...a.unpaired];
    const toggle = !tour && !done && a.links.length ? button('links', 'Review named copies', '', 'sm') : '';
    return panel(
      `<h3>${included} of ${a.links.length} named copies included</h3>
    <p>${a.links.length ? 'A name beside a misplaced value is only a clue. Check each suggestion.' : 'No matching named copies to update.'}</p>
    ${toggle}${
      skipped.length
        ? `<details><summary>${count(skipped.length, 'mention')} left for review</summary>
       ${skipped.map((c) => `<p class="mt">${esc(c.path)} · ${esc(field(c))}<br><small>${esc(c.reason)}</small></p>`).join('')}</details>`
        : ''
    }
    ${!done && a.partial ? button('whole', 'Resolve remaining rows', '', 'sm') : ''}`,
      'pad stack tight info outside',
    );
  }
  function chooseCopies() {
    const a = plan.alignment;
    const list = a.links
      .map(
        (c, i) => `<div class="stack tight reference"><label class="inline">
     <input type="checkbox" data-link="${i}" ${c.include ? 'checked' : ''}>${esc(c.path)} · ${esc(field(c))}</label>
     ${comp(c.before, c.after)}</div>`,
      )
      .join('');
    dialog(
      'Which copies should follow?',
      `<p>Uncheck quotations, historical records and anything uncertain. Your receipt lists what you left for review.</p>
    <div class="row">${button('markAll', 'Select all', 'yes', 'sm')}${button('markAll', 'Column only', 'no', 'sm')}</div>
    <div class="stack">${list}</div>`,
      button('setLinks', 'Update preview', '', 'primary'),
    );
  }
  function gainPanel(a, q) {
    const gain = a?.oneAnswer;
    if (!gain || !q.component) return '';
    const picked = Number(q.key.split('.')[1]);
    const yieldNow = gain.scores.find((s) => s.row === picked);
    if (!yieldNow) return '';
    const best = gain.row === picked;
    const compare = gain.scores
      .map(
        (s) =>
          `<div class="row between"><span class="fill">${esc(a.owners[s.row])}</span><b>+${s.minimum}</b></div>`,
      )
      .join('');
    return `<div class="stack tight info">
    <p>${yieldNow.minimum ? `With any answer, at least <b>${count(yieldNow.minimum, 'more row')}</b> will be settled.` : 'Some answers may leave all these rows on hold.'} This includes rows confirmed correct.</p>
    ${
      gain.compared > 1
        ? `<details><summary>Why ask about ${esc(a.owners[picked])}?</summary>
      <p class="mt">${q.method === 'minimax' ? 'This question minimizes the most answers you might need to finish.' : 'This question guarantees the most settled rows after one answer.'} Here’s the lowest gain across each person’s possible answers.</p>
      <div class="stack tight mt">${compare}</div></details>`
        : ''
    }
    ${!best && !tour ? button('strategy', 'Ask about ' + esc(a.owners[gain.row]) + ' · at least ' + gain.minimum + ' more', 'one', 'sm') : ''}
    ${q.method === 'one-answer' && !tour && !a.skip.length && a.depth > 1 ? button('strategy', 'Minimize questions to finish', 'fewest', 'link') : ''}
  </div>`;
  }
  function chooseClues(index) {
    const a = repairs[index];
    dialog(
      'Which columns still agree?',
      `<div class="stack">
    <p>Use ${esc(a.index)} to reconstruct ${esc(a.column)} in ${esc(a.target)}. Both lists must represent the same set of people or records.</p>
    ${a.anchors.map((k, i) => `<label class="inline"><input type="checkbox" data-anchor="${i}" checked>${esc(k)}</label>`).join('')}
    <p>Uncheck clues that might be wrong. If a clue is blank, it won’t rule out a match.</p>
    <label class="inline"><input id="follow" type="checkbox" checked>Also preview copies next to the same name</label>
    </div>`,
      button('reconstruct', 'Build preview', index, 'primary'),
    );
  }

  function tableChooser() {
    const selects = (id, skip) =>
      `<select id="${id}">${tables.map((t, i) => `<option value="${i}" ${i === skip ? 'selected' : ''}>${esc(t.name)} · ${count(t.records, 'row')}</option>`).join('')}</select>`;
    dialog(
      'Choose two exports',
      `<label>List to repair${selects('targetFile', 0)}</label>
    <label>Supporting records${selects('indexFile', 1)}</label>
    <p>The two exports must cover the same people or objects. Only the list and copies you confirm can change.</p>`,
      button('columns', 'Pair columns', '', 'primary'),
    );
  }
  let rosterMap;
  function mapColumns() {
    const t = tables[Number($('#targetFile').value)];
    const u = tables[Number($('#indexFile').value)];
    if (!t || !u || t === u || t.records !== u.records) {
      say('Select two different lists with the same number of records.');
      return;
    }
    if (!t.keys.length || !u.keys.length || !t.writable.length) {
      dialog(
        'Check these exports',
        '<p>Each file needs a unique, nonempty identifier. The list also needs a separate, editable column.</p>',
        button('tableChooser', 'Choose files'),
      );
      return;
    }
    rosterMap = [t, u];
    const options = (file, keys, prefer) =>
      keys
        .map(
          (k) =>
            `<option value="${esc(k)}" ${prefer === k ? 'selected' : ''}>${esc(k)} · ${esc(file.sample[file.header.indexOf(k)] || 'empty')}</option>`,
        )
        .join('');
    const owner = t.keys.find((k) => /^(name|person|member|id|item|volunteer)$/i.test(k)) || t.keys[0];
    const damaged =
      t.writable.find((k) => /email|pass|code|address/i.test(k)) || t.writable.find((k) => k !== owner);
    const supplied =
      u.keys.find((k) => k === damaged) ||
      u.keys.find((k) => /email|pass|code|address/i.test(k)) ||
      u.keys[0];
    dialog(
      'Pair columns',
      `<div class="stack"><h3>${esc(t.name)}</h3><p>Each menu shows a sample from the first record.</p>
     <label>Stable identifier<select id="ownerKey">${options(t, t.keys, owner)}</select></label>
     <label>Column to reconstruct<select id="damaged">${options(t, t.writable, damaged)}</select></label>
     <h3>${esc(u.name)}</h3>
     <label>Possible values<select id="sourceKey">${options(u, u.keys, supplied)}</select></label>
     <h3>Trust only matching clues</h3><p>Blanks give no evidence. Leave out any pair that might be wrong.</p>
     ${t.header
       .map(
         (k, i) => `<label class="mapping"><span>${esc(k)}<small>${esc(t.sample[i] || 'empty')}</small></span>
       <select data-mapping="${i}"><option value="">Ignore</option>
       ${options(u, u.header, k !== damaged && k !== supplied ? k : null)}</select></label>`,
       )
       .join('')}
     <label class="inline"><input type="checkbox" id="follow">Preview named copies too</label></div>`,
      button('useColumns', 'Build preview', '', 'primary'),
    );
  }
  function applyMapping() {
    const [t, u] = rosterMap;
    const column = $('#damaged').value,
      ownerKey = $('#ownerKey').value,
      indexKey = $('#sourceKey').value;
    const clues = Array.from(sheet.querySelectorAll('[data-mapping]'))
      .filter((x) => x.value)
      .map((x) => [t.header[Number(x.dataset.mapping)], x.value]);
    if (
      column === ownerKey ||
      !clues.length ||
      new Set(clues.map((x) => x[1])).size !== clues.length ||
      clues.some(([k, v]) => k === column || v === indexKey)
    ) {
      say(
        'Choose a separate identifier and at least one unique clue pair. Exclude the columns being repaired.',
      );
      return;
    }
    const follow = !!$('#follow').checked;
    close();
    return showPlan({
      kind: 'align',
      target: t.name,
      index: u.name,
      column,
      ownerKey,
      indexKey,
      anchors: clues.map((pair) => pair[0]),
      anchorMap: Object.fromEntries(clues),
      follow,
    });
  }
  function intentCard() {
    if (
      !suggestion ||
      (fixing && ws.history.length > 1 && !['quote', 'revise'].includes(suggestion.request.kind)) ||
      tour
    )
      return '';
    const s = suggestion,
      e = s.source;
    return panel(
      `<div class="row between"><h2>${s.request.kind === 'quote' ? 'Trace the quote through your files' : 'Suggested correction'}</h2><span class="pill">Check the match</span></div>
    <div class="row between wrap"><span>${esc(e.path)} · ${esc(field(e))}</span>${comp(e.observed, s.after)}</div>
    <small>${esc(e.label)} · ${esc(e.actor)}${e.current ? '' : ' · Earlier version'}</small>
    ${
      s.request.kind === 'quote'
        ? `<label class="intendedQuantity">Intended quantity
      <input id="desired" type="number" inputmode="numeric" min="1" max="1000000" step="1" value="${s.request.quantity}">
      <small>${query ? 'Check the correction before continuing.' : 'This was the earlier quantity. Change it if you meant something else.'}</small></label>`
        : ''
    }
    ${s.keep.map((c) => `<p>Keep ${esc(field(c))} in ${esc(c.path)} at ${value(c.value)}</p>`).join('')}
    ${s.unresolved.length ? hint('Couldn’t identify what to keep for “' + esc(s.unresolved.join('”, “')) + '”. Edit the description or choose fields yourself.') : ''}
    ${s.alternatives ? '<small>Other entries have similar values. Verify the selected source.</small>' : ''}
    <div>${button('suggest', 'Preview this correction ' + icon('arrow'), '', 'primary', !!s.unresolved.length)}</div>`,
      'pad stack',
    );
  }
  function protectCard(p, done) {
    if (!p.protected?.length) return '';
    return panel(
      `<h3>Keeping by request</h3>
    ${p.protected
      .map(
        (
          c,
        ) => `<div class="row between wrap"><div class="stack tight"><small>${esc(c.path)} · ${esc(field(c))}</small>${value(c.value)}</div>
       ${done || p.alignment ? '' : button('unpin', 'Remove', c.id, 'link')}</div>`,
      )
      .join('')}
    ${p.protected.some((c) => c.override) ? '<p>Keeping a calculated value overrides its rule for this repair. Later steps use the retained value.</p>' : ''}`,
      'pad stack info',
    );
  }
  function searchScreen() {
    const current = ws.history.length < 2 && ws.kind === 'home';
    let cards = matches
      .map((e, i) =>
        button(
          'select',
          `${fileIcon(e.path)}<div class="fill stack tight"><h3>${esc(e.path)} · ${esc(field(e))}</h3>
      <small>${esc(e.label)} · ${esc(e.actor)}</small></div>${fixing ? value(e.observed) : comp(e.previous, e.observed)}${icon('right')}`,
          i,
          'cellAction',
        ),
      )
      .join('');
    const empty = blank(
      'No matching changes',
      'Try a value, file name, or a few words from a saved moment. You can also correct a value in the current files.',
      `<div>${button('fixing', 'Search current values', 'yes')}</div>`,
    );
    return (
      title('What went wrong?', 'Describe the mistake, then choose the change you meant.') +
      searchForm() +
      (tour
        ? ''
        : `<div class="row wrap">${button('fixing', 'Past changes', 'no', 'sm ' + (!fixing ? 'primary' : ''))}${button('fixing', 'Current values', 'yes', 'sm ' + (fixing ? 'primary' : ''))}</div>`) +
      intentCard() +
      (!tour
        ? `<div>${button('agentWork', icon('agent') + 'Review an assistant’s proposal', '', 'sm')}</div>`
        : '') +
      (!tour && tables.length >= 2
        ? `<div class="row wrap">${button('tableChooser', icon('sheet') + 'Pair two CSV files', '', 'sm')}<small>Reconstruct a mixed-up column from surviving records</small></div>`
        : '') +
      (repairs.length
        ? '<div class="stack"><h2>Repair from surviving records</h2>' +
          panel(repairs.map(rosterCard).join('')) +
          '</div>'
        : '') +
      (current && !repairs.length
        ? hint(
            'This is your first saved copy. Correct a value now, or save another moment after an edit to build a history.',
          )
        : '') +
      (cards
        ? `<div class="stack"><h2>${fixing ? 'Choose a value to correct' : query ? 'Matching changes' : 'Recent changes'}</h2>${panel(cards)}</div>`
        : repairs.length
          ? ''
          : tour
            ? blank(
                'Try the included change',
                'This tour contains one selected mistake.',
                button('example', 'Back to the example'),
              )
            : empty) +
      skipped()
    );
  }
  function skipped() {
    return ws.skipped.length
      ? panel(
          `<details class="info"><summary class="row">${icon('right', 'chev')}${count(ws.skipped.length, 'file')} skipped</summary><div class="pad stack">${ws.skipped.map((e) => `<p>${esc(e.name)} · ${esc(e.reason)}</p>`).join('')}</div></details>`,
        )
      : '';
  }
  function currency(q, cents) {
    return (
      esc(q.currency) +
      (cents / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    );
  }
  function quoteHold(q) {
    if (!q.held.length) return '';
    const held = q.held.filter((x) => x.status === 'uncertain');
    const stable = q.held.length - held.length;
    const rows = [...held, ...q.held.filter((x) => x.status !== 'uncertain')];
    return `<details class="quoteHold"><summary class="row">${icon('right', 'chev')}<span>Left alone · ${held.length} uncertain${stable ? ' · ' + stable + ' unchanged' : ''}</span></summary>
       <div class="stack">${rows
         .map(
           (c) => `<div><h3>${esc(c.path)} · ${esc(c.field)}</h3>
       ${c.context ? '<p>' + esc(c.context) + '</p>' : ''}<small>${esc(c.why)}</small></div>`,
         )
         .join('')}</div></details>`;
  }
  function packingPanel(inv) {
    if (!inv) return '';
    const selected = inv.options[inv.selected];
    return `<div class="quoteBasis stack tight">
      <h3>${esc(inv.path)} · ${esc(inv.label)} comes from a formula</h3>
      <p>${
        selected
          ? esc(selected.label) + ' changes from ' + selected.before + ' to ' + selected.after + '.'
          : 'Each option changes one input. The worksheet will still calculate the quantity and the price.'
      }</p>
      <small>Keeping ${esc(inv.field)} = ${esc(inv.formula)} · ${count(inv.options.length, 'single-input option')}</small>
      ${inv.options
        .filter((s) => s.low !== s.high)
        .map(
          (s) =>
            `<small>${esc(s.label)} can range from ${s.low} to ${s.high}. Choose the exact value you meant.</small>`,
        )
        .join('')}
    </div>`;
  }
  function quotePanel(p) {
    const q = p.quote,
      current = q.saved.at(-1),
      result = q.result;
    const money = (n) => currency(q, n);
    const terms = q.policy === 'rate' ? q.rateBps / 100 + '% off' : money(current.discount) + ' off';
    const hasFee = q.saved.some((s) => s.fee);
    const row = (tag, s, cls = '') =>
      `<tr class="${cls}"><th scope="row">${tag}</th><td>${s.quantity}</td><td>${money(s.gross)}</td><td>${s.discount ? '−' + money(s.discount) : '—'}</td>${hasFee ? '<td>' + money(s.fee) + '</td>' : ''}<td>${money(s.total)}</td></tr>`;
    const rows = q.saved
      .map((s, i) => row(i === q.saved.length - 1 ? 'Today' : 'Copy ' + (i + 1), s))
      .join('');
    const compare = result
      ? row('Proposed', result, 'proposed')
      : Object.entries(q.possibilities)
          .map(([k, s]) => row(k === 'fixed' ? 'Fixed' : q.rateBps / 100 + '%', s, 'possible'))
          .join('');
    return panel(
      `<div class="pad stack">
      <div class="row between wrap"><span class="pill">${q.saved.length} price stages</span>
      <small>${q.included.length} local files · Nothing sent</small></div>
      <div class="quoteResult"><div><small>Quantity</small><h2>${current.quantity} → ${q.quantity}</h2></div>
      <div><small>${result ? 'Total with the discount' : 'Two possible totals'}</small>
      <h2>${
        result
          ? money(result.total)
          : Object.values(q.possibilities)
              .map((s) => money(s.total))
              .join(' or ')
      }</h2></div></div>
      <p>${
        result
          ? `${q.quantity} × ${money(result.unit)} each${result.discount ? ', with ' + terms : ''}${result.fee ? ', plus ' + money(result.fee) + ' in charges' : ''}.`
          : `The discount came to ${money(current.discount)} on ${money(current.gross)}. Both deals fit the saved amounts. They give different totals for ${q.quantity}.`
      }</p>
      <div class="quoteTable" tabindex="0" role="region" aria-label="Saved prices and corrected totals">
      <table><thead><tr><th>Version</th><th>Qty</th><th>Subtotal</th><th>Discount</th>${hasFee ? '<th>Fees</th>' : ''}<th>Total</th></tr></thead>
      <tbody>${rows}</tbody><tfoot>${compare}</tfoot></table></div>
      <small>${q.saved.some((v, i) => i && q.saved[i - 1].quantity === v.quantity && v.discount > q.saved[i - 1].discount) ? 'The discount increased while the quantity stayed the same. ' : ''}Matching edits suggest a link. Check that all the files belong to this order.</small>
      ${packingPanel(q.inverse)}
      ${q.onlyCurrent?.length ? '<small>Only today’s copies of ' + q.onlyCurrent.map(esc).join(' and ') + ' were available. See Evidence for the links.</small>' : ''}
      ${(q.uncertain || []).map((x) => hint('Left undecided · ' + esc(x))).join('')}
      ${quoteHold(q)}
    </div>`,
      'hero quote',
    );
  }
  function quoteEvidence(p) {
    const q = p.quote;
    const names = {
      quantity: 'Quantity',
      unit: 'Unit price',
      gross: 'Subtotal',
      total: 'Total',
      fee: 'Charge',
      discount: 'Discount amount',
      rate: 'Discount rate',
    };
    return `<div class="sections"><div class="pad stack">
      <h3>What moved together</h3>
      ${q.onlyCurrent?.map((name) => `<p>${esc(name)} · ${q.drafts.includes(name) ? 'The order reference, quantity, unit price, discount and total match. No earlier draft was supplied.' : 'The current worksheet calculates the subtotal and total from matching inputs. No earlier worksheet was supplied.'}</p>`).join('') || ''}
      ${packingPanel(q.inverse)}
      ${q.streams.map((s) => `<p>${esc(s.path)} · ${s.observations === 1 ? '1 copy' : s.observations + ' copies'} · ${count(s.stages, 'price stage')}</p>`).join('')}
      <small>Copies are ordered within each file. A save that leaves the numbers unchanged does not add a price stage.</small>
      <p>UNWIND compared the quantities and prices in the saved documents. A matching pattern can suggest a connection. It cannot prove who copied what.</p>
      ${q.ranking.length ? `<h3>Why this question</h3><p>${q.inverse ? 'The quantity depends on which input you want to keep. ' : ''}First settle the order price. Then prefer the question that resolves the most price amounts, breaking ties by the largest price difference and then the number of values.</p>${q.ranking.map((a, i) => `<div><b>${i === 0 ? 'Asked · ' : ''}${esc(a.question)}</b><p>${count(a.moneyFields, 'price amount')} · ${currency(q, a.spreadCents)} largest difference · ${count(a.fields, 'value')} in all</p></div>`).join('')}` : ''}
      </div>${q.links
        .map(
          (
            x,
          ) => `<div class="timeline">${icon('path')}<div class="stack tight"><h3>${esc(x.path)} · ${esc(x.spans.at(-1)[0])}</h3>
        <small>${esc(names[x.role])} · ${q.included.includes(x.path) ? 'In this comparison' : 'Left out'}</small>
        <p>${x.spans.map((span) => (span ? esc(span[3]) : '—')).join(' → ')}</p></div></div>`,
        )
        .join('')}</div>`;
  }
  function agreement(d, policy) {
    return policy === 'fixed' ? currency(d, d.fixedCents) + ' off' : d.rateBps / 100 + '% off';
  }
  // This comparison is advisory. Only an engine preview can authorize a change.
  function agreementChoices(d, quantity) {
    if (!Number.isSafeInteger(quantity) || quantity < 1 || quantity > 1000000)
      return '<p>Enter a whole quantity between 1 and 1,000,000.</p>';
    const gross = quantity * d.result.unit;
    if (gross > 1e12) return '<p>That subtotal is too large to check.</p>';
    return d.modes
      .map((mode) => {
        const cut =
          mode === 'fixed' ? d.fixedCents : Number((BigInt(gross) * BigInt(d.rateBps) + 5000n) / 10000n);
        const unchanged = quantity === d.result.quantity && cut === d.result.discount;
        const label = cut > gross ? 'Saving exceeds subtotal' : currency(d, gross - cut + d.result.fee);
        const status = unchanged ? (d.policy === mode ? 'Current order' : 'Same price') : 'Preview';
        return button(
          'revisePolicy',
          `<span>${status} · ${agreement(d, mode)}</span><strong>${label}</strong>`,
          mode,
          'wide between wrap',
          unchanged || cut > gross,
        );
      })
      .join('');
  }
  function revisedOrder(p, done) {
    const d = p.decision,
      a = d.previous,
      b = d.result;
    const changed = d.links.filter((x) => x.versions.length > 1);
    return panel(
      `<div class="pad stack">
      <div class="row between wrap"><h2>${done ? 'Revised order' : 'Revise the order'}</h2>
        <span class="pill">${count(Object.keys(p.writes).length, 'file')}</span></div>
      <div class="quoteResult">
        <div><small>Quantity</small><h2>${a.quantity === b.quantity ? b.quantity + ' kept' : a.quantity + ' → ' + b.quantity}</h2></div>
        <div><small>Order total</small><h2>${currency(d, a.total)} → ${currency(d, b.total)}</h2></div>
      </div>
      <div class="quoteBasis stack tight">
        <h3>${d.previousPolicy === d.policy ? 'Keep ' + agreement(d, d.policy) : agreement(d, d.previousPolicy) + ' → ' + agreement(d, d.policy)}</h3>
        <p>${b.quantity} × ${currency(d, b.unit)} − ${currency(d, b.discount)}${b.fee ? ' + ' + currency(d, b.fee) : ''} = ${currency(d, b.total)}</p>
      </div>
      <p>${changed.length ? 'Later edits in ' + count(changed.length, 'field') + ' kept. ' : ''}Check the wording around each number. Recorded calculations follow the revised price.</p>
      <div>${button('tab', 'See how the numbers were traced ' + icon('arrow'), 'reason', 'link')}</div>
      </div>`,
      'hero quote',
    );
  }
  function decisionEvidence(d) {
    const names = {
      quantity: 'Quantity',
      unit: 'Unit price',
      gross: 'Subtotal',
      discount: 'Saving',
      total: 'Total',
      rate: 'Rate',
      fee: 'Fee',
    };
    return `<div class="pad stack tight">
      <h3>From the last approval to today</h3>
      <p>For a single stated total, UNWIND checks the amount, currency and any named product. In ordinary prose, every best match must put the number in the same place. Confirm that its meaning still fits.</p>
      ${d.preserve.map((x) => `<p>Kept by your earlier request · ${esc(x.path)} · ${esc(x.field)}</p>`).join('')}
      <small>Earlier receipt</small><code class="code">${esc(d.digest)}</code>
    </div>${d.links
      .map(
        (link) => `<div class="timeline">${icon('path')}<div><h3>${esc(link.path)} · ${esc(link.field)}</h3>
        <p>${link.roles.map((x) => names[x.role] || esc(x.role)).join(' · ')} · ${count(link.versions.length, 'version')} checked</p></div></div>`,
      )
      .join('')}`;
  }
  function hero(p, done) {
    if (p.quote) return quotePanel(p);
    if (p.decision) return revisedOrder(p, done);
    const r = p.roots[0];
    const primary = String(r.before).length + String(r.after).length > 14 ? 'long' : '';
    const routes = [];
    let sorted = p.changes.filter((c) => !p.roots.some((r) => r.id === c.id));
    const named =
      ws.kind === 'dinner' ? ['/tables', '/room', 'sheet1!B2'] : ['/van', 'Subject', 'keys/DTSTART'];
    sorted.sort(
      (x, y) =>
        (named.includes(x.field) ? named.indexOf(x.field) : 10) -
        (named.includes(y.field) ? named.indexOf(y.field) : 10),
    );
    for (const c of sorted) {
      if (routes.length > 2) break;
      if (routes.some((x) => x.field === c.field) || String(c.after) === String(r.after)) continue;
      routes.push(c);
    }
    const lines = routes.length;
    const stroke =
      lines === 1
        ? 'M0 50H30'
        : lines === 2
          ? 'M0 50H5Q12 50 12 43V32Q12 25 19 25H30M5 50Q12 50 12 57V68Q12 75 19 75H30'
          : 'M0 50H30M5 50Q12 50 12 43V23Q12 16.6 19 16.6H30M5 50Q12 50 12 57V77Q12 83.4 19 83.4H30';
    const chain = lines
      ? `<div class="routes"><svg viewBox="0 0 32 100" preserveAspectRatio="none" aria-hidden="true"><path d="${stroke}"/></svg>
     ${routes.map((c) => `<div class="branch"><div><small class="truncate">${esc(field(c))} · ${esc(c.path)}</small>${comp(c.before, c.after, true)}</div></div>`).join('')}</div>`
      : '';
    return panel(
      `<div class="rootHero ${lines ? '' : 'solo'}">
    <div class="stack"><div class="row muted">${fileIcon(r.path)}<span class="truncate">${esc(r.path)}</span></div>
      <div class="rootValue ${primary}">${value(r.before, 'was')}${icon('arrow')}<span class="sr">to</span>${value(r.after, 'to')}</div>
      <div><h3>${esc(field(r))}${p.roots.length > 1 ? ' and ' + count(p.roots.length - 1, 'other change') : ''}</h3><small>${esc(r.actor)} · ${p.request.kind === 'reverse' ? 'Earlier recovery' : 'Selected change'}</small></div>
      ${r.current === false && p.request.kind !== 'reverse' ? `<p class="info">Correcting an earlier input. ${r.live != null ? 'Today’s value is ' + esc(r.live) + '. Check below to see what survives.' : ''}</p>` : ''}
      ${
        !done && !tour && p.roots.length === 1 && p.request.kind !== 'reverse'
          ? `<div class="stack tight">
      ${button('correctPast', 'Enter what it should have been', '', 'link')}
      ${p.request.kind === 'fix' && r.previous != null ? button('usePrevious', 'Use the previous value', '', 'link') : ''}</div>`
          : ''
      }
    </div>${chain}</div>
    ${p.reversal?.transferred?.length ? '<p class="pad">Later wording kept around the restored numbers. Check each sentence below.</p>' : ''}
    <div class="later row between wrap"><span>${count(p.changes.length, 'change')}${p.alternatives.length ? ' agreed so far · ' + p.alternatives.length + ' depend on your answer' : ' across ' + count(Object.keys(p.writes).length, 'file')}</span>
    ${button('tab', 'See why ' + icon('arrow'), 'reason', 'link')}</div>`,
      'hero',
    );
  }
  function canPin(p, c) {
    return (
      !tour &&
      !c.formula &&
      page === 'review' &&
      !p.proposal &&
      !p.quote &&
      !p.decision &&
      !p.alignment &&
      p.request.kind !== 'reverse' &&
      !p.roots.some((r) => r.id === c.id) &&
      !Object.hasOwn(p.request.resolve || {}, c.id)
    );
  }
  function reviewRows(p) {
    const keys = [
      ['changes', 'Changes', p.changes.length],
      ['kept', 'Preserved', p.kept.length],
      ['reason', 'Evidence', ''],
    ];
    const nav = `<div class="tabset" aria-label="Preview sections">${keys.map(([k, t, n]) => `<button data-act="tab" data-val="${k}" aria-pressed="${tab === k}">${t}<b>${n}</b></button>`).join('')}</div>`;
    if (tab === 'reason') {
      if (p.quote) return panel(nav + quoteEvidence(p), 'review');
      const inferred = Object.values(p.forced);
      const rows = p.steps
        .map((step) => {
          const reads = step.reads.map((id) => p.steps.find((s) => s.id === id)).filter(Boolean);
          return `<div class="timeline">${icon(step.reads.length ? 'path' : 'undo')}<div class="stack tight"><h3>${esc(step.path)} · ${esc(field(step))}${step.current ? '' : ' <small>Earlier version</small>'}</h3><p>${esc(step.actor)} · ${esc(step.reason)}</p>
      ${reads.length ? `<small>Uses ${reads.map((e) => esc(e.path) + ' / ' + esc(field(e))).join(', ')}</small>` : ''}</div></div>`;
        })
        .join('');
      if (p.decision)
        return panel(
          nav +
            '<div class="sections">' +
            decisionEvidence(p.decision) +
            '<h3 class="pad">How the changes travel</h3>' +
            rows +
            '</div>',
          'review',
        );
      return panel(
        nav +
          `<div class="sections"><div class="pad stack tight">
      <h3>${p.worlds === '1' ? 'One history fits the evidence' : esc(p.worlds) + ' histories fit the evidence'}</h3>
      <p class="info">${p.question ? 'Your choice can change the result.' : 'All remaining explanations agree on the proposed values.'} ${inferred.length ? 'The recorded values narrow the options to ' + esc(inferred.join(', ')) + '.' : ''}</p>
      <p class="info">UNWIND checks recorded calculations against the original values, then changes the selected input. A matching word alone needs confirmation.</p>
      ${tour ? '' : button('model', 'Inspect the calculation', '', 'sm')}</div>${rows}</div>`,
        'review',
      );
    }
    const kept = tab === 'kept';
    const source = kept ? p.kept : p.changes;
    const groups = new Map();
    for (const c of source) {
      if (!groups.has(c.path)) groups.set(c.path, []);
      groups.get(c.path).push(c);
    }
    const paths = [...groups.keys()].sort(
      (a, b) => Number(b === p.roots[0].path) - Number(a === p.roots[0].path),
    );
    const rows = paths
      .map((name, i) => {
        const list = groups.get(name),
          first = list[0];
        return `<details ${i === 0 ? 'open' : ''}><summary class="row file">${fileIcon(name, 'filetype')}
      <div class="fill"><h3>${pathLabel(name)}</h3><small>${count(list.length, 'field')} · ${esc(first.actor)}</small></div>
      ${kept ? '' : comp(first.before, first.after, true)}${icon('right', 'chev')}</summary>
      <div class="entries">${list.map((c) => `<div class="field"><div><h3>${esc(field(c))}</h3><span class="detail">${esc(c.reason || c.actor)}</span></div><div>${kept ? value(c.value) + `<p>${esc(c.why)}</p>` : comp(c.before, c.after)}${!kept && canPin(p, c) ? '<div>' + button('pin', 'Keep as is', c.id, 'link') + '</div>' : ''}</div></div>`).join('')}</div></details>`;
      })
      .join('');
    const maybe = kept
      ? ''
      : p.alternatives
          .map(
            (c) =>
              `<div class="fine stack tight"><h3>${esc(c.path)} · ${esc(field(c))}</h3><p class="info">Possible results · ${c.options.map((o) => (o.blocked ? 'Needs review' : esc(o.value))).join(' or ')}</p>${canPin(p, c) ? button('pin', 'Keep as is', c.id, 'link') : ''}</div>`,
          )
          .join('');
    return panel(
      nav +
        `<div class="sections">${rows || maybe ? '' : '<p class="pad">No fields in this section.</p>'}${rows}${maybe}</div>`,
      'review',
    );
  }
  function outside(p) {
    return panel(
      `<div class="row">${icon('external', 'warm')}<h2>Outside this recovery</h2></div>
    ${p.external.map((e) => `<div class="stack tight"><div class="row"><span class="pill alert">${esc(e.status || 'Check')}${e.simulated ? ' · Example' : ''}</span></div><h3>${esc(e.label)}</h3>${e.comparison ? `<p><small>Recorded · stays as it was</small><br>${esc(e.comparison.recorded)}</p><p><small>With these corrections</small><br>${e.comparison.certain ? esc(e.comparison.recalculated) : 'Several results remain possible.'}</p>` : ''}<p>${esc(e.next || 'Check this separately before taking any further action.')}</p></div>`).join('')}
    ${(p.earlierReports || []).map((x) => `<div class="stack tight"><h3>${esc(x.label)}</h3><p>Recorded earlier · ${esc(x.recorded)}</p><small>This report used earlier versions. Check it separately.</small></div>`).join('')}
    <p>${p.localMessages?.length ? 'Delivery status unknown for ' + p.localMessages.map(esc).join(', ') + '. This changes the local copy only. ' : ''}${p.external.length || p.earlierReports?.length ? '' : 'No affected external actions were identified. '}Sent messages, shared calendars and bookings stay as they are. UNWIND only changes local files.</p>`,
      'outside pad stack info',
    );
  }
  let proposed;
  function setupOptions() {
    if (tour) return compareOptions();
    const f = plan.flexible;
    const example = ws.kind === 'kits';
    const options = (list, selected) =>
      list
        .map(
          (c, i) =>
            `<option value="${i}" ${i === selected ? 'selected' : ''}>${esc(field(c))} · ${esc(c.path)} · now ${esc(c.observed)}</option>`,
        )
        .join('');
    const total = f.targets.findIndex((c) => c.path === 'Estimate.xlsx' && c.field === 'sheet1!B3');
    dialog(
      'What could you change?',
      `<p>We can look for a result that works under every remaining explanation. Choose a small change you’d be willing to review.</p>
    <label>Flexible input<select id="flexibleField">${options(f.inputs, 0)}</select></label>
    <label>Allow an increase of up to<input type="number" id="flexAmount" min="1" max="12" value="${example ? 3 : 1}"></label>
    <label>Limit the result for<select id="guardField"><option value="" ${!example ? 'selected' : ''}>No limit</option>${options(f.targets, example ? total : -1)}</select></label>
    <label>Maximum value<input type="number" id="guardAmount" value="${example ? 116 : ''}" placeholder="Optional"></label>
    ${example ? '<small>Each kit costs $4, plus $20 delivery per order. Both pack sizes fit the original order for 72 kits.</small>' : ''}
    <small>Only declared calculations are evaluated. Include all quantities that matter to your decision. Nothing will be ordered.</small>`,
      button('calculateOptions', 'Compare options', '', 'primary'),
    );
  }
  async function compareOptions() {
    const f = plan.flexible;
    let spec;
    if (!tour) {
      const input = f.inputs[Number($('#flexibleField').value)];
      const amount = Number($('#flexAmount').value);
      const which = $('#guardField').value;
      const cap = $('#guardAmount').value.trim();
      const limit = Number(cap);
      if (
        !Number.isInteger(amount) ||
        amount < 1 ||
        amount > 12 ||
        !Number.isSafeInteger(Number(input.observed) + amount)
      ) {
        say('Use an increase from 1 to 12.');
        return;
      }
      if ((which !== '' && (!cap || !Number.isSafeInteger(limit))) || (which === '' && cap)) {
        say('Choose both a field and its whole-number limit, or leave both blank.');
        return;
      }
      const options = Array.from({ length: amount }, (_, i) => {
        const x = Number(input.observed) + i + 1;
        return { value: typeof input.observed === 'string' ? String(x) : x, cost: i + 1 };
      });
      spec = {
        schema: 'unwind.flex/1',
        levers: [{ event: input.id, options }],
        limits: which === '' ? [] : [{ event: f.targets[Number(which)].id, atMost: limit }],
        questions: 4,
      };
    }
    const r = await rpc('consider', { request: plan.request, answers: plan.answers, spec });
    proposed = r.noQuestion;
    if (r.alreadyCorrect) {
      dialog(
        'Already correct',
        '<p>The earlier input has no surviving effect on the selected files. No edits are needed.</p>',
        '',
      );
      return;
    }
    const lever = r.spec.levers[0];
    const input = f.inputs.find((c) => c.id === lever.event);
    const rule = r.spec.limits[0];
    const guard = rule && f.targets.find((c) => c.id === rule.event);
    const through = r.frontier.find((x) => !x.questions);
    const original = r.frontier.find((x) => !x.maxCost);
    const label = esc(field(input));
    const total = guard && through ? (through.tree.changes[guard.id] ?? guard.observed) : null;
    const detail = guard ? `<p>${esc(field(guard))} must stay at or below ${esc(rule.atMost)}.</p>` : '';
    let alternatives = '';
    if (original && guard && original.questions === 1) {
      const scenarios = original.tree.branches
        .map((b) => {
          const choice =
            original.tree.key === plan.question.key
              ? plan.question.options.find((x) => x.index === b.index)?.label
              : 'Answer ' + (b.index + 1);
          const val = b.next.changes?.[guard.id] ?? guard.observed;
          return `<div class="row between"><span>${esc(choice)}</span><b>${esc(val)}</b></div>`;
        })
        .join('');
      alternatives = `<div class="stack tight"><h3>With the original ${label.toLowerCase()}</h3>
      <p>One answer would settle ${esc(field(guard))}.</p>${scenarios}</div>`;
    }
    const recommendation = through
      ? `<div class="stack tight"><h3>Without guessing</h3>
    <div class="row between"><span>${label}</span>${comp(input.observed, proposed.adjust[input.id] ?? input.observed, true)}</div>
    ${guard ? `<div class="row between"><span>${esc(field(guard))}</span><b>${esc(total)}</b></div>` : ''}
    <p>This is the smallest allowed increase that gives the same edits under all ${esc(r.population)} possible histories.</p></div>`
      : hint(
          `No permitted adjustment gives a single result under all the remaining explanations. ${r.worldsWithoutRemedy ? 'At least one possibility has no acceptable outcome.' : 'Check the original question or change the range.'}`,
        );
    const table = r.actions
      .map(
        (a) => `<div class="optionLine"><b>${esc(a.adjust[input.id] ?? input.observed)}</b>
    <span>${a.failed ? 'Some results ruled out' : a.outcomes === 1 ? 'Same edits in every case' : count(a.outcomes, 'possible result')}</span></div>`,
      )
      .join('');
    dialog(
      'Compare ways to recover',
      `<p>Consider increasing ${label.toLowerCase()} by up to ${lever.options.length}. The original facts stay uncertain.</p>
     ${detail}${recommendation}${alternatives}
     <details class="info"><summary>See all ${r.actions.length} choices</summary><div class="mt">${table}</div></details>
     <small>This checks recorded rules and limits only. Review the entire result before confirming.</small>`,
      proposed
        ? button('useOption', 'Preview this adjustment', '', 'primary')
        : tour
          ? ''
          : button('options', 'Change the range'),
    );
  }
  function worksheetDetails(p) {
    if (!p.cacheUpdates?.length) return '';
    const rows = p.cacheUpdates
      .map(
        (c) => `<div class="stack tight"><h3>${esc(c.path)} · ${esc(c.field)}</h3>
      <small>=${esc(c.formula)}</small>
      <span>${c.after === null ? 'Restore empty saved result' : 'Save ' + esc(c.after) + ' for apps that read stored results'}</span></div>`,
      )
      .join('');
    return panel(
      `<details><summary>${count(p.cacheUpdates.length, 'worksheet result')} to refresh</summary>
       <p class="info mt">Formulas stay intact. A saved result can be missing even when the calculated value is unchanged.</p>
       <div class="stack mt">${rows}</div></details>`,
      'pad stack',
    );
  }
  function adjustmentCard(p, done) {
    if (!p.adjustments?.length && !p.guards?.length) return '';
    return panel(
      `<h3>Additional choices</h3>
      ${p.adjustments.map((c) => `<div class="row between wrap"><span>${esc(c.path)} · ${esc(field(c))}</span>${comp(c.before, c.after, true)}</div>`).join('')}
      ${p.guards
        .map(
          (
            c,
          ) => `<p>${esc(field(c))} ${c.test.atMost != null ? '≤ ' + esc(c.test.atMost) : c.test.atLeast != null ? '≥ ' + esc(c.test.atLeast) : '= ' + esc(c.test.equals)}
      · ${c.met ? 'Limit met' : 'Check limit'}</p>`,
        )
        .join('')}
      <p>${esc(p.worlds)} possible ${p.worlds === '1' ? 'history remains' : 'histories remain'}. ${p.ready ? 'Each gives the same edits.' : ''}</p>
      ${done ? '' : button('clearOption', 'Return to the original question', '', 'link')}`,
      'pad stack',
    );
  }
  function decision(p, done) {
    let body = '';
    if (done) {
      body = `<div class="row success">${icon('check')}<h2>Recovery recorded</h2></div>
      <p>${date(activeReceipt.time)} · ${count(Object.keys(p.writes).length, 'file')}</p>
      <div class="stack tight"><small>Verified receipt</small><code class="code">${esc(activeReceipt.digest)}</code></div>
      ${activeReceipt.editableOrder ? button('reviseOrder', 'Change quantity or discount', activeReceipt.id, 'wide primary') : ''}
      ${button('reverse', icon('undo') + 'Preview reversal', activeReceipt.id, activeReceipt.editableOrder ? 'wide' : 'wide primary')}
      ${button('export', icon('save') + 'Export evidence', activeReceipt.id, 'wide')}`;
    } else if (p.proposal?.pending.length) {
      const held = p.proposal.rows.filter((r) => p.proposal.pending.includes(r.group)).length;
      body = `<h2>${count(held, 'edit')} on hold</h2><p>A newer edit, a changed condition or a missing rule prevents these updates. You can leave their groups out.</p>
      ${p.changes.length ? button('deferHeld', 'Preview the other ' + count(p.changes.length, 'edit'), '', 'wide primary') : button('search', 'Find another change')}`;
    } else if (p.alignment?.conflict) {
      body = `<h2>Nothing will be changed</h2><p>The records cannot be matched one to one with these clues.</p>${button('search', 'Review the clues')}`;
    } else if (p.alignment?.allDeferred) {
      body = `<h2>Remaining questions deferred</h2><p>UNWIND will leave those rows alone.</p>
        ${p.alignment.released ? button('partial', 'Review just ' + count(p.alignment.released, 'row'), '', 'wide primary') : ''}
        ${button('resetSkipped', 'See the questions again')}`;
    } else if (p.question) {
      const q = p.question;
      body = `<div class="row between"><span class="pill">${q.worst === 1 ? 'One question' : q.worst ? 'Up to ' + count(q.worst, 'question') : 'Your choice'}</span>${previousAnswers.length ? button('answerBack', 'Back', '', 'link') : ''}</div>
      <h2>${esc(q.question)}</h2>
      <p>${q.method === 'inverse' ? 'The total stays the same. Choose what to change in the workbook.' : p.quote ? count(q.fields, 'value') + (q.fields === 1 ? ' depends' : ' depend') + ' on this choice. ' + (q.spreadCents ? 'The largest price difference is ' + currency(p.quote, q.spreadCents) + '.' : '') : q.component ? 'These records remain linked · ' + esc(q.component.join(', ')) : count(p.alternatives.length, 'field') + ' could change. Review the possible results below.'}</p>
      ${p.quote?.ranking.length > 1 ? button('tab', 'Why this question?', 'reason', 'link') : ''}
      ${gainPanel(p.alignment, q)}
      ${
        q.examples
          ? '<details class="info" open><summary>Matched ' +
            q.examples.length +
            ' saved moments</summary><p>These values moved together. Only you can confirm why.</p><div class="stack tight mt">' +
            q.examples
              .slice(-5)
              .map(
                (e) =>
                  '<div class="row between">' + value(e.source) + icon('arrow') + value(e.target) + '</div>',
              )
              .join('') +
            '</div></details>'
          : ''
      }
      <div class="stack tight choices">${q.options.map((opt) => button('answer', esc(opt.label) + icon('right'), opt.index, 'choice wide')).join('')}</div>
      ${p.flexible && (!tour || ws.kind === 'kits') ? button('options', 'I don’t know · explore alternatives', '', 'wide') : ''}
      ${q.component && !tour ? button('skipIdentity', 'I don’t know this person', '', 'link') : ''}
      ${p.alignment?.released && q.component ? button('partial', 'I’m unsure · preview just ' + count(p.alignment.released, 'row'), '', 'wide') : ''}
      ${
        q.key === 'quote.terms'
          ? `<details class="quoteHold"><summary class="row">${icon('right', 'chev')}Unsure? Get the question to ask</summary>
        <div><p class="copyable">For ${p.quote.quantity} at ${currency(p.quote, p.quote.saved.at(-1).unit)} each, did we agree on ${currency(p.quote, p.quote.saved.at(-1).discount)} off or ${p.quote.rateBps / 100}% off? That means ${currency(p.quote, p.quote.possibilities.fixed.total)} or ${currency(p.quote, p.quote.possibilities.rate.total)} in total.</p><small>Select the text to copy. Nothing is sent.</small></div></details>`
          : ''
      }
      <small>No files have changed.</small>`;
    } else if (p.blocked.length || p.errors.length) {
      body = `<h2>Check before continuing</h2>${p.errors.map((e) => `<p>${esc(e)}</p>`).join('')}${p.blocked.map((c, i) => `<div class="stack tight"><h3>${esc(c.path)} · ${esc(field(c))}</h3><p>${esc(c.why)}</p>${button('resolveValue', 'Review value', i, 'wide')}</div>`).join('')}`;
    } else if (p.ready) {
      body = `<div class="row between"><h2>Ready to review</h2>${previousAnswers.length ? button('answerBack', 'Change answer', '', 'link') : ''}</div>
      <div class="projection"><div><b>${p.changes.length}</b><small>Changes</small></div><div><b>${Object.keys(p.writes).length}</b><small>Files</small></div>${p.alignment ? `<div><b>${p.alignment.released}</b><small>Roster edits</small></div>` : `<div><b>${p.kept.length}</b><small>Later fields kept</small></div>`}</div>
      ${
        tour
          ? '<p>Read-only tour. Open the Mac app to apply changes to a fresh example.</p>' +
            button(
              'example',
              previousAnswers.length ? 'Try the other answer' : 'Restart example',
              '',
              'wide primary',
            )
          : `<p>Review the changed fields. You’ll confirm the files in a separate step. A receipt lets you reverse the recovery.</p>
        ${button('reviewAll', 'Review all changes ' + icon('arrow'), '', 'wide primary')}`
      }`;
    } else {
      body = `<h2>No changes needed</h2><p>A later edit or your answers left the current files intact.</p>${previousAnswers.length ? button('answerBack', 'Change answer') : button('search', 'Find another change')}`;
    }
    const conflicts = (p.conflicts || [])
      .map((c) =>
        hint(
          '<strong>Recorded ' +
            esc(c.actual) +
            ' instead of ' +
            esc(c.expected) +
            '</strong><p>' +
            esc(c.basis) +
            '</p>',
        ),
      )
      .join('');
    const repairable = (p.conflicts || []).filter((c) => !p.roots.some((x) => x.id === c.id));
    const shortcut =
      page === 'review' &&
      !p.alignment &&
      !p.proposal &&
      p.request.kind !== 'reverse' &&
      repairable.length > 1 &&
      p.question &&
      !p.request.honor
        ? button('useRules', 'Use all ' + repairable.length + ' stated rules', '', 'wide')
        : '';
    const selected = p.request.honor?.length
      ? `<p class="info">Using ${count(p.request.honor.length, 'stated rule')} on the corrected inputs.</p>`
      : '';
    return panel(conflicts + selected + shortcut + body, 'decision pad stack');
  }
  function proposalPanel(p, done) {
    const offer = p.proposal;
    const held = offer.rows.filter((x) => x.status === 'held');
    const renewed = offer.rows.filter((x) => x.status === 'recalculated');
    const sources = offer.sources.filter((x) => x.id !== x.current);
    const summary = `<div class="pad stack">
     <div class="row between wrap"><h2>${esc(offer.actor)}</h2><span class="pill">${offer.stale ? 'Earlier inputs' : 'Current inputs'}</span></div>
     <p>${ws.kind === 'late' ? 'This example assistant read 84 volunteers before you corrected the count to 48 and changed the ride. ' : ''}UNWIND checked its calculations against both versions. It did not run the assistant again.</p>
     <div class="projection"><div><b>${offer.rows.length}</b><small>Proposed edits</small></div>
     <div><b>${renewed.length}</b><small>Recalculated</small></div>
     <div><b>${held.length}</b><small>On hold</small></div></div>
     ${
       sources.length
         ? `<details><summary>See ${count(sources.length, 'changed input or destination')}</summary><div class="stack mt">
       ${sources.map((x) => `<div class="stack tight"><small>${esc(x.path)} · ${esc(field(x))}</small>${comp(x.before, x.now)}</div>`).join('')}</div></details>`
         : ''
     }
   </div>`;
    const headings = {
      held: 'Hold',
      proposed: 'As proposed',
      rechecked: 'Still valid',
      recalculated: 'Recalculated',
      unchanged: 'Already there',
      link: 'Keep value and adopt rule',
    };
    const rows = offer.rows
      .map(
        (x) => `<div class="offerRow">
    <div class="row between wrap"><h3>${esc(x.path)} · ${esc(field(x))}</h3>
       <small class="${x.status === 'held' ? 'warm' : 'muted'}">${x.deferred ? 'Left out' : headings[x.status]}</small></div>
    <div class="row between wrap"><span class="info">${x.status === 'recalculated' ? 'Assistant → updated' : 'Assistant suggested'}</span>
       ${x.status === 'recalculated' ? comp(x.offered, x.after) : value(x.offered)}</div>
    ${x.reason ? `<p class="info">${esc(x.reason)} Kept value · ${value(x.before)}</p>` : ''}
    <small>Group · ${esc(x.group)}</small></div>`,
      )
      .join('');
    const controls = !done && !tour ? button('chooseGroups', 'Choose groups', '', 'sm') : '';
    return panel(
      `${summary}<div class="sections offerList">${rows}</div>
     <div class="pad stack tight"><p class="info">The assistant supplied its name and the rules it used. Unreported dependencies may be missing. Check the actual file changes below.</p>
     <div>${controls}</div></div>`,
      'hero',
    );
  }
  function selectGroups() {
    const p = plan.proposal;
    const groups = [...new Set(p.rows.map((x) => x.group))];
    const opts = groups.map((g, i) => {
      const held = p.held.includes(g);
      const checked = !(plan.request.defer || []).includes(g) && !held;
      return `<label class="inline"><input type="checkbox" data-group="${i}" ${held ? 'disabled' : ''} ${checked ? 'checked' : ''}>
      ${esc(g)} · ${held ? 'On hold' : count(p.rows.filter((r) => r.group === g).length, 'edit')}</label>`;
    });
    dialog(
      'Choose assistant edits',
      `<p>Keep related changes together. A new proposal will be needed for anything left out.</p><div class="stack">${opts.join('')}</div>`,
      button('useGroups', 'Update preview', '', 'primary'),
    );
  }
  function assistantForm() {
    dialog(
      'Review a local proposal',
      `<p>Paste a proposal from a cooperating assistant for this folder. It needs the original UNWIND observation. Only supported calculations can be replayed.</p>
    <label>Proposal JSON<textarea id="agentPacket" rows="6" spellcheck="false" placeholder="unwind.proposal/1"></textarea></label>
    <div>${button('share', 'Choose fields for an assistant', '', 'sm')}</div>
    <details><summary>How an assistant can prepare this</summary><p class="mt">Use the local CLI with the history folder for this workspace. An observation reveals document values. Share only with a trusted local tool.</p>
    <code class="code">${esc(ws.historyPath || '')}</code></details>`,
      button('importOffer', 'Check proposal', '', 'primary'),
    );
  }
  async function shareFields() {
    const observation = await rpc('observation');
    shareHead = observation.head;
    const rows = observation.fields
      .map(
        (e) => `<label class="inline reference"><input type="checkbox" data-share="${esc(e.id)}">
    <span class="fill">${esc(e.path)} · ${esc(field(e))}<br>${value(e.observed)}</span></label>`,
      )
      .join('');
    dialog(
      'Choose fields to share',
      `<p>Select only the inputs and destinations your assistant needs. The snapshot will include their file names, values and version IDs.</p>
    ${hint('The exported file is readable. A connected assistant can share these values with its provider. Nothing is sent by UNWIND.')}
    <div class="stack shareFields">${rows}</div>`,
      button('saveFields', 'Save snapshot…', '', 'primary'),
    );
  }
  function reviewScreen(done = false) {
    const p = plan;
    const h = done
      ? 'Recovery receipt'
      : p.proposal
        ? 'Review assistant work'
        : p.alignment
          ? 'Reconstruct a column'
          : p.request.kind === 'reverse'
            ? 'Reverse a recovery'
            : 'Recovery preview';
    const top =
      !tour && !done && p.quote && ws.kind !== 'home'
        ? button('connect', icon('plus') + 'Try my files', '', 'sm')
        : tour
          ? button('example', icon('undo') + 'Reset example', '', 'sm')
          : done
            ? button('receipts', icon('left') + 'Recoveries', '', 'sm')
            : button('search', icon('left') + 'Choose another change', '', 'sm');
    return (
      title(
        h,
        done
          ? 'These are the changes made at the time of recovery.'
          : p.request.kind === 'reverse'
            ? 'Check what can still be reversed today.'
            : 'Review the result before anything changes.',
        top,
      ) +
      (done || p.request.kind === 'reverse'
        ? ''
        : tour
          ? panel('<p>' + esc(query) + '</p>', 'fine')
          : searchForm()) +
      `<div class="grid"><div class="stack primaryContent">${p.proposal ? proposalPanel(p, done) : p.alignment ? matchingScreen(p, done) : hero(p, done)}${protectCard(p, done)}${adjustmentCard(p, done)}${worksheetDetails(p)}${p.alignment?.conflict || !p.roots.length ? '' : reviewRows(p)}</div>
    <div class="side stack">${decision(p, done)}${p.alignment ? alignChoices(p, done) : ''}${outside(p)}
    ${panel(
      `<div class="row">${icon('shield')}<h3>${tour ? 'Recorded example' : 'Local files only'}</h3></div>
    <p>${['roster', 'passes'].includes(ws.kind) ? 'Only today’s files are available. The matching uses the two CSV files and your choices.' : ws.kind === 'home' ? (ws.protected ? 'The history database is password protected. Exported files are readable.' : 'The history database contains readable copies of your files.') : ws.kind === 'seating' ? 'Two offline Qwen3 replies to fictional tasks. The rental assistant received the first answer. Later edits are scripted. Nothing was sent.' : 'This example uses fictional data and scripted steps. Nothing was sent.'}</p>${button('help', 'How recovery works', '', 'link')}`,
      'aux info pad stack tight',
    )}</div></div>` +
      skipped()
    );
  }
  function historyScreen(recoveries = false) {
    const list = recoveries ? ws.receipts : ws.history;
    const rows = list
      .map((e) =>
        button(
          recoveries ? 'receipt' : 'moment',
          `${icon(e.id ? 'receipt' : 'time')}<div class="stack tight fill"><h3>${esc(e.label)}</h3><small>${esc(e.actor)} · ${count(e.count, 'field')} · ${date(e.time)}</small></div>${e.id ? '<span class="pill">Recovery</span>' : ''}${icon('right')}`,
          recoveries ? e.id : e.seq,
          'cellAction',
        ),
      )
      .join('');
    const watch =
      tour || recoveries
        ? ''
        : panel(
            `<div class="row between wrap"><div class="stack tight fill"><h2>Save while open</h2>
    <p class="info">Check this folder every 15 seconds while you’re using UNWIND. Only changes saved to disk can be recorded. Capturing pauses during review.</p></div>
    <label class="inline"><input type="checkbox" id="watch" ${watching ? 'checked' : ''}>${watching ? 'On' : 'Off'}</label></div>`,
            'pad',
          );
    return (
      title(
        recoveries ? 'Recoveries' : 'History',
        recoveries
          ? 'Inspect a verified receipt or preview a reversal.'
          : 'Choose a saved moment to see the edits it contains.',
      ) +
      watch +
      (rows
        ? panel(rows)
        : blank(
            'No recoveries yet',
            'A receipt will appear here after you approve a recovery.',
            button('search', 'Find a mistake'),
          )) +
      skipped()
    );
  }
  function helpScreen() {
    return (
      title('How UNWIND works', 'You choose what to record and which files to change.') +
      panel(
        `<div class="pad"><h2>Start with a work folder</h2><p>Choose a small, local folder with the files you care about. Select earlier versions in order, or save moments before and after a task. For a quote, try “I typed 42 instead of 24. Keep the discount.” With no earlier copy, use Current values to enter the correction yourself.</p></div>
    <div class="pad"><h2>A column was sorted on its own</h2><p>Use two CSV files in the same folder. Choose the roster’s stable identifier and the column that got mixed up. A second list must contain all the possible values. Pair trusted clues, such as Route in one list and Run in the other. Select only evidence you trust. You can repair a safe subset without guessing a missing identity.</p></div>
    <div class="pad"><h2>When you don’t know an answer</h2><p>If another recorded numeric input could affect the same result, you can test a small increase. Set a limit for a result that matters. UNWIND compares the possible edits for every allowed choice. You decide whether to make an adjustment or leave things alone.</p></div>
    <div class="pad"><h2>Check the links</h2><p>Search uses the words, numbers, file names and labels in your saved history. A connected assistant can record how it calculated a value. We check those steps against the saved results. Ordinary files don’t say who copied what, so we ask about possible matches. Missing or unrecorded effects may remain.</p></div>
    <div class="pad"><h2>Inspect before you apply</h2><p>Compare both versions, including changes inside a file you edited later. A question appears if different explanations lead to different results. Stop if the recorded source or a suggested change looks wrong. A separate confirmation authorizes the exact plan.</p></div>
    <div class="pad"><h2>Keep control of your copies</h2><p>UNWIND supports text and Markdown, JSON scalars, simple CSV, local calendar files, plain unsent email drafts and parts of Word and Excel files. Supported worksheet rules include simple whole-number arithmetic, vertical sums and pack-size rounding. Formulas stay in place. Nested folders, accounts, unsupported fields and live cloud services are outside this view.</p><div class="stack mt">${fileScope()}</div></div>
    <div class="pad"><h2>Privacy and receipts</h2><p>History stays under Application Support on this Mac until you remove it. New folders offer password protection for the history database. Without it, private copies are readable by your account. Exported evidence includes readable file contents. Lock a protected history or quit to close it. A receipt can detect changes against a saved fingerprint. It cannot prove who recorded an action or reconstruct an unobserved event.</p>
    ${tour ? '' : button('storage', icon('folder') + 'Show history storage', '', 'mt')}</div>`,
        'help sections',
      )
    );
  }
  function pendingScreen() {
    const r = ws.pending;
    const methods = {
      finish: 'Finish recovery',
      reverse: 'Reverse this attempt',
      preserve: 'Save unexpected copies',
      accept: 'Keep the current files',
    };
    const status = {
      before: 'Original',
      after: 'Updated',
      changed: 'Edited again',
      unavailable: 'Unavailable',
    };
    const actions = Object.entries(r.choices || {})
      .map(([key, item]) => {
        const text = {
          finish: 'Apply only the remaining edits.',
          reverse: 'Return the files that changed to their earlier values.',
          preserve:
            'Set unexpected staging files aside as separate, readable copies. You can inspect them before continuing. No document will be overwritten.',
          accept:
            'An independent edit interrupted recovery. Preserve today’s files exactly as they are and record them as a new saved moment. The earlier recovery will end incomplete.',
        }[key];
        return panel(
          `<h2>${methods[key]}</h2><p>${text}</p>
      ${
        item.changes.length
          ? item.changes
              .map(
                (c) =>
                  `<div class="stack tight"><h3>${esc(c.path)} · ${esc(c.field)}</h3>${comp(c.before, c.after)}</div>`,
              )
              .join('')
          : item.copies
            ? Object.values(item.copies)
                .map((v) => `<bdi class="code">${esc(v)}</bdi>`)
                .join('')
            : '<p>No additional document changes.</p>'
      }
      ${button('resolve', methods[key] + '…', key, key === 'finish' ? 'primary' : '')}`,
          'pad stack',
        );
      })
      .join('');
    return (
      title(
        'A recovery was interrupted',
        'UNWIND checked each file and its temporary copy before offering these choices.',
        button('reload', 'Check again'),
      ) +
      panel(
        `<div class="pad stack"><h2>${esc(r.label)}</h2>${Object.entries(r.files)
          .map(
            ([name, s]) =>
              `<div class="row between"><span>${esc(name)}</span><b>${esc(status[s] || s)}${r.stages[name] === 'changed' ? ' · Check copy' : ''}</b></div>`,
          )
          .join('')}</div>`,
      ) +
      (actions ||
        hint(
          'Some documents or staging files are unavailable. Check the folder and permissions before trying again.',
        ))
    );
  }
  function paint(keep = false) {
    const y = window.scrollY;
    if (!ws) {
      main.innerHTML = `<main class="opening"><h1>UNWIND</h1><p role="alert">${esc(error || 'Opening your folder…')}</p>${button('start', 'Try again')}</main>`;
      return;
    }
    let body = ws.pending
      ? pendingScreen()
      : page === 'search'
        ? searchScreen()
        : page === 'review'
          ? reviewScreen()
          : page === 'done'
            ? reviewScreen(true)
            : page === 'history'
              ? historyScreen()
              : page === 'receipts'
                ? historyScreen(true)
                : helpScreen();
    const warning = error
      ? hint(
          `<div role="alert" class="stack tight"><strong>${esc(error)}</strong><div>${button('reload', 'Reload history', '', 'sm')}</div></div>`,
        )
      : '';
    main.innerHTML = `<div class="shell">${sidebar()}<div class="page">${bar()}<main class="stack spread">${warning}${body}</main></div></div>`;
    window.scrollTo(0, keep ? y : 0);
  }
  async function find(text = '', current = fixing) {
    const res = await rpc('find', { query: text, fix: current });
    tables = res.tables || [];
    suggestion = res.suggestion;
    repairs = res.repairs || [];
    matches = res.matches;
    query = text;
    fixing = current;
    page = 'search';
    paint();
  }
  async function showPlan(request, answers = {}, fromQuestion = false) {
    const next = await rpc('preview', { request, answers });
    if (!fromQuestion) previousAnswers = [];
    plan = next;
    page = 'review';
    tab = 'changes';
    paint();
  }
  async function sample() {
    const q = demoPrompts[ws.kind] || '';
    if (ws.offer) {
      query = q;
      return showPlan({ kind: 'proposal', packet: ws.offer });
    }
    const res = await rpc('find', { query: q });
    repairs = res.repairs || [];
    if (['quote', 'packing', 'rethink'].includes(ws.kind) && res.suggestion) {
      query = q;
      matches = res.matches;
      return showPlan(res.suggestion.request);
    }
    if (['roster', 'passes'].includes(ws.kind) && repairs.length) {
      query = q;
      matches = [];
      fixing = false;
      return showPlan(ws.kind === 'passes' ? { ...repairs[0], strategy: 'one' } : repairs[0]);
    }
    if (!res.matches.length) return find();
    query = q;
    matches = res.matches;
    fixing = false;
    await showPlan({ kind: 'undo', event: matches[0].id });
  }
  async function activate(state, example = true) {
    if (!state) return;
    close();
    ws = state;
    plan = undefined;
    activeReceipt = undefined;
    query = '';
    fixing = false;
    previousAnswers = [];
    matches = [];
    repairs = [];
    tables = [];
    suggestion = undefined;
    proposed = undefined;
    rosterMap = undefined;
    shareHead = undefined;
    watching = false;
    if (ws.pending) {
      page = 'history';
      paint();
      return;
    }
    if (example && ws.firstLook && !ws.receipts.length) {
      query = demoPrompts[ws.kind];
      plan = ws.firstLook;
      page = 'review';
      paint();
      return;
    }
    if (
      example &&
      demoPrompts[ws.kind] &&
      (!ws.receipts.length || ws.offer || (ws.kind === 'rethink' && ws.receipts.length === 1))
    )
      return sample();
    if (ws.receipts.length) {
      page = 'receipts';
      paint();
      return;
    }
    await find('', ws.history.length < 2);
  }
  async function reviewCurrentFiles(action) {
    ws = await rpc('state', { compare: true });
    if (!ws.recentEdits) return false;
    const copies = ws.recentEdits.changes;
    dialog(
      'Include your latest edits?',
      `<div class="stack"><p>${count(copies.length, 'file')} changed since the last saved moment.</p>
        <div>${copies.map((c) => `<div class="row between"><strong>${esc(c.path)}</strong><span class="pill">${esc(c.status)}</span></div>`).join('')}</div>
        <p>Save the latest copies in local history to check what can still be changed. Your working files stay as they are.</p>${fileScope()}</div>`,
      button('saveRecent', 'Save edits and continue', action, 'primary'),
    );
    return true;
  }
  async function loadReceipt(id) {
    const data = await rpc('receipt', { id });
    plan = data.plan;
    activeReceipt = data;
    page = 'done';
    tab = 'changes';
    paint();
  }
  function connect() {
    dialog(
      'Add a local folder',
      `<div class="stack"><p>Choose the folder with today’s documents. UNWIND will save private copies of supported files at the top level. It won’t follow links, open accounts or edit anything during setup.</p>
    <p>If your saved copies sit together, use matching names such as Quote v1, Quote v2 and Quote. UNWIND treats the unnumbered file as current.</p>
    <p>History includes full readable files and stays on this Mac until you remove it. Choose a small folder outside cloud sync.</p>
    <label class="inline"><input id="protect" type="checkbox" checked>Protect this history with a password</label>
    <small>Use a new password you can keep. There is no password reset. Your original documents and any exported evidence keep their usual protection.</small>
    <label class="inline"><input id="earlier" type="checkbox">I have earlier versions in separate folders</label>
    <label id="copyCount" hidden>How many earlier folders?
      <input id="copies" type="number" value="1" min="1" max="24" step="1">
      <small>Choose today’s folder first, then the others from oldest to newest. Use matching filenames. For a negotiated quote, include a copy before the mistake and one before the discount.</small></label>
    <label class="inline"><input id="gitHistory" type="checkbox">Read up to 30 local Git revisions of these files</label></div>`,
      button('choose', 'Choose folder…', '', 'primary'),
    );
  }
  function changeValue(e, mode) {
    dialog(
      mode === 'fix'
        ? 'Enter the correction'
        : mode === 'correct'
          ? 'Correct this input'
          : 'Decide what to keep',
      `<div class="stack"><h3>${esc(e.path)} · ${esc(field(e))}</h3><p>${mode === 'correct' ? 'Value at this step' : 'Current value'}</p>${value(e.observed ?? e.before)}
    <label>${mode === 'correct' ? 'Value you intended' : 'Final value'}<textarea id="replacement" rows="3">${esc(e.observed ?? e.before)}</textarea></label></div>`,
      button(mode, 'Preview', '' + e.id, 'primary'),
    );
  }
  function reviewAll() {
    const rows = plan.changes
      .map(
        (c) =>
          `<div class="stack tight"><h3>${esc(c.path)} · ${esc(field(c))}</h3>${comp(c.before, c.after)}</div>`,
      )
      .join('');
    dialog(
      'Review every change',
      `<div class="stack">${fileScope()}</div><div class="stack spread">${rows}</div>
    ${plan.localMessages?.length ? hint('Confirm that these are your local draft copies. Delivery status is unknown for ' + plan.localMessages.map(esc).join(', ') + '. An earlier delivery cannot be changed.') : ''}
    ${plan.quote?.inverse ? packingPanel(plan.quote.inverse) : ''}
    ${plan.quote ? hint('Checked ' + plan.quote.saved.length + ' price stages. Proposed total ' + currency(plan.quote, plan.quote.result.total) + '. No email will be sent.') + quoteHold(plan.quote) : ''}
    ${plan.alignment ? hint('Using ' + esc(plan.alignment.index) + ' as the source of ' + esc(plan.alignment.column) + ' values. Clues · ' + mappingText(plan.alignment) + '. ' + (plan.alignment.partial ? 'Partial repair. Unresolved rows remain. ' : '') + (plan.alignment.deferred.length + plan.alignment.unpaired.length) + ' mentions left for review.') : ''}
    ${
      plan.proposal?.rows.some((x) => !x.deferred && x.status === 'link')
        ? hint(
            'You will also adopt calculations for ' +
              plan.proposal.rows
                .filter((x) => !x.deferred && x.status === 'link')
                .map((x) => esc(x.path) + ' · ' + esc(field(x)))
                .join(', ') +
              '. Their values stay the same.',
          )
        : ''
    }
    ${plan.proposal ? hint(esc(plan.proposal.actor) + ' · Omitted groups · ' + esc(plan.request.defer?.join(', ') || 'None') + '. A new proposal will be needed for omitted work.') : ''}
    ${protectCard(plan, true)}${adjustmentCard(plan, true)}${worksheetDetails(plan)}${outside(plan)}<p class="small">If an edit arrives after this preview, UNWIND will ask you to check again.</p>`,
      button('apply', `Continue with ${count(Object.keys(plan.writes).length, 'file')}…`, '', 'primary'),
    );
  }
  async function act(key, v = '') {
    switch (key) {
      case 'start':
        return activate(await rpc('start', { firstLook: true }));
      case 'menu':
        $('.shell').classList.toggle('expanded');
        if ($('.shell').classList.contains('expanded')) $('#dismissMenu').focus();
        else $('#menu').focus();
        return;
      case 'close':
        return close();
      case 'space':
        return activate(await rpc('state', { workspace: v }));
      case 'unlock':
        return activate(await rpc('unlock', { workspace: v }));
      case 'lock':
        return activate(await rpc('lock'));
      case 'connect':
        return connect();
      case 'choose': {
        const compare = $('#earlier').checked,
          git = $('#gitHistory').checked,
          protect = $('#protect').checked,
          copies = compare ? Number($('#copies').value) : 0;
        if (compare && (!Number.isInteger(copies) || copies < 1 || copies > 24)) {
          return say('Enter a whole number from 1 to 24.');
        }
        close();
        const next = await rpc('connect', { compare, git, protect, copies });
        if (next) await activate(next);
        return;
      }
      case 'demo': {
        const found = ws.workspaces.find((w) => w.kind === v && !w.unavailable);
        if (found) {
          const other = await rpc('state', { workspace: found.id });
          if ((!other.receipts.length || other.offer) && !other.pending) return activate(other);
        }
        return activate(await rpc('demo', { example: v, firstLook: true }));
      }
      case 'example':
        return sample();
      case 'search':
        if (tour) return sample();
        await find('', ws.history.length < 2 && ws.kind === 'home');
        $('#query').focus();
        return;
      case 'fixing':
        return find($('#query').value, v === 'yes');
      case 'agentWork':
        return assistantForm();
      case 'share':
        return shareFields();
      case 'saveFields': {
        const fields = Array.from(sheet.querySelectorAll('[data-share]'))
          .filter((x) => x.checked)
          .map((x) => x.dataset.share);
        if (!fields.length || fields.length > 256) {
          say('Select 1 to 256 fields.');
          return;
        }
        const result = await rpc('saveSnapshot', { head: shareHead, fields });
        if (result) {
          close();
          say(count(result.fields, 'field') + ' saved in a readable file. Nothing was sent.');
        }
        return;
      }
      case 'importOffer': {
        let packet;
        try {
          packet = JSON.parse($('#agentPacket').value);
        } catch {
          say('Paste a complete JSON proposal.');
          return;
        }
        close();
        return showPlan({ kind: 'proposal', packet });
      }
      case 'chooseGroups':
        return selectGroups();
      case 'useGroups': {
        const groups = [...new Set(plan.proposal.rows.map((x) => x.group))];
        const defer = Array.from(sheet.querySelectorAll('[data-group]'))
          .filter((x) => !x.checked)
          .map((x) => groups[Number(x.dataset.group)]);
        close();
        return showPlan({ ...plan.request, defer });
      }
      case 'deferHeld':
        return showPlan({
          ...plan.request,
          defer: [...new Set([...(plan.request.defer || []), ...plan.proposal.held])],
        });
      case 'useRules': {
        const honor = plan.conflicts.filter((c) => !plan.roots.some((x) => x.id === c.id)).map((c) => c.id);
        return showPlan({ ...plan.request, honor }, plan.answers, true);
      }
      case 'options':
        return setupOptions();
      case 'calculateOptions':
        return compareOptions();
      case 'useOption':
        close();
        return showPlan(proposed, plan.answers, true);
      case 'clearOption': {
        const { adjust, limits, ...request } = plan.request;
        return showPlan(request, plan.answers, true);
      }
      case 'tableChooser':
        return tableChooser();
      case 'columns':
        return mapColumns();
      case 'useColumns':
        return applyMapping();
      case 'suggest':
        if (suggestion.request.kind === 'quote') {
          const quantity = Number($('#desired').value);
          if (
            !Number.isSafeInteger(quantity) ||
            quantity <= 0 ||
            quantity > 1000000 ||
            quantity === suggestion.request.wrong
          ) {
            return say('Enter a different positive whole quantity.');
          }
          return showPlan({ ...suggestion.request, quantity });
        }
        return showPlan(suggestion.request);
      case 'correctPast':
        return changeValue(plan.roots[0], 'correct');
      case 'correct': {
        const value = $('#replacement').value;
        close();
        return showPlan({ kind: 'fix', event: v, value, protect: plan.request.protect || [] });
      }
      case 'usePrevious':
        return showPlan({ kind: 'undo', event: plan.roots[0].id, protect: plan.request.protect || [] });
      case 'pin':
      case 'unpin': {
        const locks = new Set(plan.request.protect || []);
        if (key === 'unpin') locks.delete(v);
        else locks.add(v);
        return showPlan({ ...plan.request, protect: [...locks] }, plan.answers, true);
      }
      case 'align':
        return tour ? showPlan(repairs[Number(v)]) : chooseClues(Number(v));
      case 'reconstruct': {
        const supplied = repairs[Number(v)];
        const anchors = Array.from(sheet.querySelectorAll('[data-anchor]'))
          .filter((x) => x.checked)
          .map((x) => supplied.anchors[Number(x.dataset.anchor)]);
        const follow = !!$('#follow').checked;
        if (!anchors.length) {
          say('Select at least one trustworthy column.');
          return;
        }
        close();
        return showPlan({ ...supplied, anchors, follow });
      }
      case 'whole':
      case 'partial':
        return showPlan({ ...plan.request, partial: key === 'partial' }, plan.answers, true);
      case 'strategy':
        return showPlan({ ...plan.request, strategy: v }, plan.answers, true);
      case 'links':
        return chooseCopies();
      case 'markAll':
        for (const el of sheet.querySelectorAll('[data-link]')) el.checked = v === 'yes';
        return;
      case 'setLinks': {
        const selection = [...sheet.querySelectorAll('[data-link]')];
        const links = plan.alignment.links;
        const hidden = (plan.request.exclude || []).filter((id) => !links.some((x) => x.id === id));
        const exclude = [
          ...hidden,
          ...selection.filter((box) => !box.checked).map((box) => links[Number(box.dataset.link)].id),
        ];
        close();
        return showPlan(
          { ...plan.request, follow: selection.some((box) => box.checked), exclude },
          plan.answers,
          true,
        );
      }
      case 'skipIdentity': {
        const who = Number(plan.question.key.split('.')[1]);
        return showPlan({ ...plan.request, skip: [...(plan.request.skip || []), who] }, plan.answers, true);
      }
      case 'resetSkipped':
        return showPlan({ ...plan.request, skip: [] }, plan.answers, true);
      case 'select': {
        const e = matches[Number(v)];
        if (fixing) return changeValue(e, 'fix');
        return showPlan({ kind: 'undo', event: e.id });
      }
      case 'fix': {
        const newValue = $('#replacement').value;
        close();
        return showPlan({ kind: 'fix', event: v, value: newValue });
      }
      case 'resolveValue':
        return changeValue(plan.blocked[Number(v)], 'manual');
      case 'manual': {
        const value = $('#replacement').value;
        close();
        return showPlan(
          { ...plan.request, resolve: { ...plan.request.resolve, [v]: value } },
          plan.answers,
          true,
        );
      }
      case 'answer': {
        const prev = plan.answers;
        const next = { ...prev, [plan.question.key]: Number(v) };
        previousAnswers.push(prev);
        try {
          await showPlan(plan.request, next, true);
        } catch (err) {
          previousAnswers.pop();
          throw err;
        }
        if (window.innerWidth < 820) $('.decision').scrollIntoView({ block: 'center' });
        return;
      }
      case 'answerBack':
        return showPlan(plan.request, previousAnswers.pop() || {}, true);
      case 'tab':
        tab = v;
        paint(true);
        if (v === 'reason') $('.review').scrollIntoView({ block: 'nearest' });
        return;
      case 'model': {
        const p =
          page === 'done'
            ? (await rpc('export', { id: activeReceipt.id })).prepare.plan
            : await rpc('preview', { request: plan.request, answers: plan.answers, detail: true });
        dialog(
          'Recorded calculation',
          `<p>Version names identify specific saved values. Each recipe names the earlier versions it read. These records describe a model of what happened.</p>
        <pre>${esc(JSON.stringify(p.proof, null, 2))}</pre>`,
          '',
        );
        return;
      }
      case 'reviewAll':
        return reviewAll();
      case 'apply': {
        close();
        const res = await rpc('apply', {
          request: plan.request,
          answers: plan.answers,
          approval: plan.approval,
        });
        if (!res) return;
        ws = await rpc('state');
        await loadReceipt(res.id);
        say('Files updated and checked.');
        return;
      }
      case 'resolve': {
        const res = await rpc('resolve', {
          id: ws.pending.id,
          action: v,
          approval: ws.pending.choices[v].approval,
        });
        if (res) await activate(await rpc('state'), false);
        return;
      }
      case 'capture':
        return dialog(
          'Save this moment',
          `<label>What changed?<input id="momentLabel" maxlength="300" placeholder="Before the assistant updates my plans"></label>
        <p>Save copies of changed files from ${esc(ws.name)} in local history. This won’t modify the documents.</p>`,
          button('captureNow', 'Save moment', '', 'primary'),
        );
      case 'captureNow': {
        const label = $('#momentLabel').value;
        close();
        const r = await rpc('capture', { label });
        ws = await rpc('state');
        page = 'history';
        paint();
        say(r.captured ? 'Saved in history.' : 'No new edits to save.');
        return;
      }
      case 'moment': {
        const rows = await rpc('history', { seq: Number(v) });
        const s = ws.history.find((e) => e.seq === Number(v));
        dialog(
          s.label,
          `<p>${date(s.time)} · ${esc(s.actor)}</p><div class="stack spread">${
            rows
              .map(
                (e) =>
                  `<div class="stack tight"><h3>${esc(e.path)} · ${esc(field(e))}</h3>${comp(e.before, e.observed)}
        ${
          !e.formula &&
          e.before != null &&
          e.observed != null &&
          e.before !== e.observed &&
          (!tour || e.id === matches[0]?.id)
            ? button('historic', 'Preview undo', e.id, 'sm')
            : ''
        }</div>`,
              )
              .join('') || 'No individual field changes.'
          }</div>`,
          '',
        );
        return;
      }
      case 'historic':
        close();
        query = '';
        return showPlan({ kind: 'undo', event: v });
      case 'receipt':
        return loadReceipt(v);
      case 'saveRecent': {
        const expectedCapture = ws.recentEdits.approval;
        close();
        await rpc('capture', { label: 'Latest edits before review', expectedCapture });
        return act(v, activeReceipt.id);
      }
      case 'reviseOrder': {
        if (await reviewCurrentFiles(key)) return;
        const d = activeReceipt.editableOrder;
        return dialog(
          'Change quantity or discount',
          `<div class="stack">
            <p>Last approved · ${d.result.quantity} at ${currency(d, d.result.unit)} each with ${agreement(d, d.policy)}. Total ${currency(d, d.result.total)}.</p>
            <label>Quantity<input id="revisedCount" type="number" inputmode="numeric" min="1" max="1000000" step="1" value="${d.result.quantity}"></label>
            <p>Choose an agreement to check the files. You’ll see every proposed change before confirming.</p>
            <div id="agreementChoices" aria-live="polite" class="stack tight">${agreementChoices(d, d.result.quantity)}</div>
          </div>`,
          '',
        );
      }
      case 'revisePolicy': {
        const quantity = Number($('#revisedCount').value);
        if (!Number.isSafeInteger(quantity) || quantity <= 0 || quantity > 1000000)
          return say('Enter a positive whole quantity up to 1,000,000.');
        const d = activeReceipt.editableOrder;
        if (quantity === d.result.quantity && v === d.policy) return say('That is the current order.');
        query = '';
        close();
        return showPlan({ kind: 'revise', id: activeReceipt.id, quantity, policy: v });
      }
      case 'reverse':
        if (await reviewCurrentFiles(key)) return;
        query = '';
        return showPlan({ kind: 'reverse', id: v });
      case 'export':
        return dialog(
          'Export private evidence?',
          `<p>The JSON file includes copies of changed files, sources and files with preserved values, the recorded history of field values and the decisions you made. Keep it private.</p>`,
          button('saveReceipt', 'Choose location…', v, 'primary'),
        );
      case 'saveReceipt':
        close();
        if (await rpc('saveReceipt', { id: v })) say('Evidence saved.');
        return;
      case 'reveal':
      case 'storage':
        await rpc(key);
        return;
      case 'help':
      case 'receipts':
      case 'history':
        page = key;
        paint();
        return;
      case 'reload':
        return activate(await rpc('state'), false);
    }
  }
  async function perform(f) {
    if (busy) return;
    busy = true;
    error = '';
    main.querySelector('[role=alert]')?.closest('.notice')?.remove();
    main.setAttribute('aria-busy', 'true');
    const pending = setTimeout(() => say('Checking local files…'), 700);
    try {
      await f();
    } catch (e) {
      close();
      error = e.message || String(e);
      if (ws) {
        try {
          ws = await rpc('state');
        } catch {}
      }
      if (page === 'review') {
        plan = undefined;
        page = 'history';
      }
      paint();
    } finally {
      clearTimeout(pending);
      if (notice.textContent === 'Checking local files…') notice.textContent = '';
      busy = false;
      main.setAttribute('aria-busy', 'false');
    }
  }
  document.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-act]');
    if (!b) {
      if ($('.shell.expanded') && !e.target.closest('.sidebar')) $('.shell').classList.remove('expanded');
      return;
    }
    perform(() => act(b.dataset.act, b.dataset.val));
  });
  document.addEventListener('submit', (e) => {
    e.preventDefault();
    if (e.target.id === 'searchForm') {
      const q = $('#query').value;
      perform(() => find(q, page === 'search' && fixing));
    }
  });
  document.addEventListener('input', (e) => {
    if (e.target.id === 'revisedCount' && activeReceipt?.editableOrder)
      $('#agreementChoices').innerHTML = agreementChoices(
        activeReceipt.editableOrder,
        Number(e.target.value),
      );
  });
  document.addEventListener('change', (e) => {
    if (e.target.id === 'gitHistory' && e.target.checked) $('#earlier').checked = false;
    if (e.target.id === 'earlier' && e.target.checked) $('#gitHistory').checked = false;
    if (['earlier', 'gitHistory'].includes(e.target.id)) $('#copyCount').hidden = !$('#earlier').checked;
    if (e.target.id === 'watch') {
      watching = e.target.checked;
      paint(true);
    }
  });
  document.addEventListener('keydown', (e) => {
    if (sheet.open) return;
    if (e.key === 'Escape') $('.shell.expanded')?.classList.remove('expanded');
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      if ($('#query')) $('#query').select();
      else perform(() => act('search'));
    }
  });
  if (!tour)
    setInterval(() => {
      if (!watching || busy || !ws || ws.pending || sheet.open || ['review', 'done'].includes(page)) return;
      perform(async () => {
        try {
          const res = await rpc('capture', { label: 'Saved while open' });
          if (res.captured) {
            const q = $('#query')?.value;
            ws = await rpc('state');
            if (page === 'search') await find(q, fixing);
            else paint(true);
            say('New edits saved in history.');
          }
        } catch (e) {
          watching = false;
          throw e;
        }
      });
    }, 15000);
  perform(() => act('start'));
})();
