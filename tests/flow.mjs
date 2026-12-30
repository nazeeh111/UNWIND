// Exercise the real DOM event handlers against the production pipe. No network.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { createInterface } from 'node:readline';
import vm from 'node:vm';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

const project = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
process.chdir(project);
const dom = fs.existsSync('.work/dom-worker.mjs')
  ? pathToFileURL(path.resolve('.work/dom-worker.mjs')).href
  : 'linkedom';
const { parseHTML } = await import(dom);
const work = fs.mkdtempSync(path.resolve('.work/ui-'));
const base = path.join(work, 'workspaces');
const useCore = process.argv.includes('--bundle');
const bundle = 'dist/UNWIND.app/Contents/';
const ui = useCore ? bundle + 'Resources/ui/' : 'ui/';
const engine = spawn(
  useCore ? bundle + 'MacOS/unwind-core' : 'python3',
  [...(useCore ? [] : ['-B', '-m', 'unwind']), 'pipe', base],
  { stdio: ['pipe', 'pipe', 'inherit'] },
);
let pending;
const transcript = [];
const log = (text) => {
  transcript.push(text);
  console.log(text);
};
createInterface({ input: engine.stdout }).on('line', (line) => {
  const callback = pending;
  pending = undefined;
  callback.resolve(JSON.parse(line));
});
engine.on('exit', (code) => {
  if (pending) pending.reject(Error('Engine exited ' + code));
});
function rpc(packet) {
  return new Promise((resolve, reject) => {
    assert.equal(pending, undefined, 'the UI issued overlapping writes');
    pending = { resolve, reject };
    engine.stdin.write(JSON.stringify(packet) + '\n');
  });
}
let canceled = false,
  target = null,
  nextFolder = null,
  earlier = [],
  supplied = [];
const bridge = {
  postMessage: async (packet) => {
    if (packet.cmd === 'connect') {
      if (packet.git) packet.git = 30;
      else delete packet.git;
      if (packet.protect) packet._vault = 'This is a fictional QA password';
      assert(nextFolder);
      packet.root = nextFolder;
      if (packet.compare) {
        assert.equal(packet.copies, earlier.length);
        packet.earlier = earlier;
      }
    }
    if (packet.cmd === 'apply') {
      assert(packet.approval?.length === 64);
      if (canceled) {
        canceled = false;
        return { ok: true, data: null };
      }
    }
    if (packet.cmd === 'saveSnapshot') {
      return rpc({ ...packet, cmd: 'snapshot', destination: path.join(work, 'selected.json') });
    }
    if (packet.cmd === 'saveReceipt') {
      const r = await rpc({ ...packet, cmd: 'export' });
      assert(r.ok);
      fs.writeFileSync(path.join(work, 'receipt.json'), JSON.stringify(r.data));
      return { ok: true, data: true };
    }
    if (packet.cmd === 'capture') supplied.push(packet.label);
    const result = await rpc(packet);
    if (result.ok && result.data.folder && result.data.history) target = result.data.folder;
    return result;
  },
};

async function render(readOnly = false) {
  const html = fs.readFileSync(readOnly ? 'dist/UNWIND Preview.html' : ui + 'index.html', 'utf8');
  const { document } = parseHTML(html);
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const win = {
    innerWidth: 1280,
    scrollY: 0,
    scrollTo() {},
    webkit: readOnly ? undefined : { messageHandlers: { unwind: bridge } },
  };
  const timeouts = new Set();
  const later = (cb, dur) => {
    const t = setTimeout(cb, dur);
    timeouts.add(t);
    return t;
  };
  let poll;
  const context = vm.createContext({
    document,
    window: win,
    console,
    setTimeout: later,
    clearTimeout,
    setInterval: (fn) => {
      poll = fn;
    },
  });
  const sheet = $('dialog');
  Object.defineProperty(sheet, 'open', {
    get() {
      return sheet.hasAttribute('open');
    },
  });
  sheet.showModal = () => sheet.setAttribute('open', '');
  sheet.close = () => sheet.removeAttribute('open');
  const ep = document.defaultView.HTMLElement.prototype;
  // LinkeDOM omits checkbox state. Reflect the default on first read,
  // then preserve the changed property until the input is replaced.
  const inputs = document.defaultView.HTMLInputElement.prototype;
  if (!('checked' in inputs))
    Object.defineProperty(inputs, 'checked', {
      get() {
        return this._checked ?? this.hasAttribute('checked');
      },
      set(value) {
        this._checked = Boolean(value);
      },
    });
  ep.scrollIntoView ??= () => {};
  ep.select ??= () => {};
  if (readOnly) {
    const policy = $('meta[http-equiv]').getAttribute('content');
    for (const el of $$('style,script')) {
      const hash = createHash('sha256').update(el.textContent).digest('base64');
      assert(policy.includes('sha256-' + hash), 'static tour content policy differs from the document');
      if (el.tagName === 'SCRIPT') vm.runInContext(el.textContent, context);
    }
  } else vm.runInContext(fs.readFileSync(ui + 'app.js', 'utf8'), context);
  const text = () => $('#root').textContent.replace(/\s+/g, ' ').trim();
  async function settle(allowError = false) {
    for (let i = 0; i < 3000 && $('#root').getAttribute('aria-busy') === 'true'; i++) await delay(20);
    assert.equal($('#root').getAttribute('aria-busy'), 'false', 'timed out');
    if (!allowError) assert(!$('[role=alert]'), $('[role=alert]')?.textContent || text().slice(0, 570));
    assert.equal($$('h1').length, 1);
    assert(!text().includes('undefined'));
    const buttons = $$('#root button:not([disabled])');
    assert(
      buttons.every((b) => b.textContent.trim() || b.hasAttribute('aria-label')),
      'unnamed control',
    );
  }
  async function click(key, val, allowError = false, scope = document) {
    const item = scope.querySelector(
      '[data-act="' + key + '"]' + (val === undefined ? '' : '[data-val="' + val + '"]'),
    );
    assert(item && !item.hasAttribute('disabled'), key + ' ' + val + ' unavailable. ' + text().slice(0, 480));
    item.click();
    await settle(allowError);
  }
  function submit(q) {
    $('#query').value = q;
    $('#searchForm').dispatchEvent(
      new document.defaultView.Event('submit', { bubbles: true, cancelable: true }),
    );
    return settle();
  }
  try {
    await settle();
    assert.match(text(), /How was the discount agreed/);
    assert.match(text(), /297\.00/);
    assert.match(text(), /324\.00/);
    assert(!$('[data-act=reviewAll]'));
    await click('answer', 1);
    assert.match(text(), /Ready to review/);
    assert.match(text(), /24 enamel mugs/);
    assert.match(text(), /Dock 42/);
    await click('tab', 'reason');
    assert.match(text(), /What moved together/);
    await click('answerBack');
    await click('answer', 0);
    assert.match(text(), /297\.00/);
    if (readOnly) {
      await click('space', 'packing');
      assert.match(text(), /How should the order reach 72 art prints/);
      assert.match(text(), /Tubes 6 · Prints per tube 12/);
      assert.match(text(), /Tubes 8 · Prints per tube 9/);
      await click('answer', 1);
      assert.match(text(), /Prints per tube changes from 12 to 9/);
      assert.match(text(), /72 art prints at \$20 each come to \$1152/);
      assert.match(text(), /Studio 96/);
      assert.equal($$('.file').length, 3);
      await click('space', 'rethink');
      assert.match(text(), /Revise the order/);
      assert.match(text(), /324\.00 → \$297\.00/);
      assert.match(text(), /The side entrance is now open/);
      assert.match(text(), /Estimate shared with supplier/);
      assert.match(text(), /Recorded · stays as it was.*\$648.*With these corrections.*\$594/);
      assert.equal($$('.file').length, 4);
      await click('tab', 'reason');
      assert.match(text(), /From the last approval to today/);
      assert.match(text(), /2 versions checked/);
      assert(!$('[data-act=model]'));
      await click('space', 'roster');
      assert.match(text(), /Which email belongs to Eli Glass/);
      assert.equal($$('.pairrow').length, 8);
      await click('partial');
      assert.match(text(), /Partial recovery/);
      await click('whole');
      await click('answer', 5);
      assert.match(text(), /One arrangement/);
      await click('space', 'passes');
      assert.match(text(), /Which pass belongs to Dev/);
      assert.match(text(), /at least 5 more rows/);
      await click('answer', 0);
      await click('partial');
      assert.match(text(), /Partial recovery/);
      await click('whole');
      await click('answerBack');
      await click('answer', 1);
      await click('answer', 2);
      assert.match(text(), /One arrangement/);
      await click('space', 'late');
      assert.match(text(), /3 edits on hold/);
      await click('deferHeld');
      assert.match(text(), /Print 48 badges/);
      assert.match(text(), /Ready to review/);
      await click('space', 'kits');
      await click('options');
      assert.match(sheet.textContent, /92/);
      await click('useOption');
      assert.match(text(), /Limit met/);
      assert.match(text(), /116/);
      await click('clearOption');
      assert.match(text(), /How many kits/);
      await click('space', 'seating');
      assert.match(text(), /Recorded 8 instead of 11/);
      assert.match(text(), /Recorded 4 instead of 16/);
      await click('useRules');
      assert.match(text(), /Using 2 stated rules/);
      assert.match(text(), /Ready to review/);
      await click('space', 'harbor');
      assert.match(text(), /separate meeting point/);
      await click('space', 'moving');
      assert.match(text(), /Van reservation/);
      await click('space', 'dinner');
    } else {
      const source = folderHash(target);
      await click('reviewAll');
      await click('apply');
      assert.match(text(), /Recovery recorded/);
      assert.match(
        fs.readFileSync(path.join(target, 'Reply.eml'), 'utf8'),
        /24 enamel mugs for a total of \$297\.00\. Collect from Dock 42/,
      );
      await click('reverse');
      await click('reviewAll');
      await click('apply');
      assert.deepEqual(folderHash(target), source);
      log('App — saved quote versions, both deals, preserved coincidence and byte-exact reversal');
      await click('demo', 'rethink');
      const previous = folderHash(target);
      assert.match(text(), /324\.00 → \$297\.00/);
      assert.match(text(), /The side entrance is now open/);
      assert(!$('[data-act=pin]'));
      await click('reviewAll');
      await click('apply');
      assert.match(text(), /Recovery recorded/);
      assert.equal(JSON.parse(fs.readFileSync(path.join(target, 'Forecast.json'))).forecast, 594);
      const latestReply = path.join(target, 'Reply.eml');
      fs.writeFileSync(
        latestReply,
        fs.readFileSync(latestReply, 'utf8').replace('Thanks for your patience.', 'Thank you for waiting.'),
      );
      const fixed = folderHash(target);
      assert.notDeepEqual(fixed, previous);
      await click('reviseOrder');
      assert.match(sheet.textContent, /Include your latest edits/);
      assert.match(sheet.textContent, /Reply.eml/);
      await click('close');
      assert.deepEqual(folderHash(target), fixed);
      await click('reviseOrder');
      await click('saveRecent', 'reviseOrder');
      assert.deepEqual(folderHash(target), fixed);
      assert.match(sheet.textContent, /Current order · \$63\.00 off\$297\.00/);
      assert.match(sheet.textContent, /Preview · 10% off\$324\.00/);
      const quantity = $('#revisedCount');
      const countChange = (value) => {
        quantity.value = value;
        quantity.dispatchEvent(new document.defaultView.Event('input', { bubbles: true }));
      };
      countChange('3');
      assert.match(sheet.textContent, /Saving exceeds subtotal/);
      assert($('[data-act=revisePolicy][data-val=fixed]').hasAttribute('disabled'));
      countChange('28');
      assert.match(sheet.textContent, /Preview · 10% off\$378\.00/);
      assert.match(sheet.textContent, /Preview · \$63\.00 off\$357\.00/);
      await click('revisePolicy', 'rate');
      assert.match(text(), /297\.00 → \$378\.00/);
      assert.match(text(), /Thank you for waiting/);
      assert.match(text(), /Recorded earlier · \$648/);
      assert.deepEqual(folderHash(target), fixed);
      await click('reviewAll');
      await click('apply');
      assert.equal(JSON.parse(fs.readFileSync(path.join(target, 'Forecast.json'))).forecast, 756);
      assert.match(
        fs.readFileSync(path.join(target, 'Reply.eml'), 'utf8'),
        /28 enamel mugs for a total of \$378\.00\. The side entrance/,
      );
      await click('reverse');
      await click('reviewAll');
      await click('apply');
      assert.deepEqual(folderHash(target), fixed);
      log('App — amended the agreement, revised again, followed a recorded forecast and reversed');
      await click('demo', 'dinner');
    }
    assert.match(text(), /11 vases/);
    assert.match(text(), /Text to Jo/);
    const before = target && folderHash(target);
    await click('answer', 1);
    assert.match(text(), /Ready to review/);
    await click('tab', 'changes');
    assert(text().includes('to' + (18 * 28 + 100 + 11 * 15 + 96)));
    await click('answerBack');
    await click('answer', 0);
    assert.match(text(), /745/);
    assert.match(text(), /A candlelit dinner for 18 in the Garden room/);
    assert.equal($$('.file').length, 7);
    await click('tab', 'kept');
    assert.match(text(), /Pistachio/);
    assert.match(text(), /5:30 pm/);
    await click('tab', 'reason');
    assert.match(text(), /28 dollars per guest/);
    log(
      (readOnly ? 'Offline tour' : 'App') +
        ' — both answers, 7 affected files, preserved edits and inferred rate',
    );
    if (readOnly) {
      assert(!document.querySelector('[data-act=apply]'));
      await click('example');
      await click('history');
      await click('moment', '3');
      await click('close');
      await click('search');
      assert.match(text(), /11 vases/);
      log(
        'Tour — CSP hashes, eleven cases, price ambiguity, inverse quantity, partial and complete matching',
      );
      return;
    }
    await click('correctPast');
    $('#replacement').value = '32';
    await click('correct');
    assert.match(text(), /Use the previous value/);
    await click('usePrevious');
    await submit(
      'I typed eighty-one guests instead of eighteen, but keep all eleven vases and the pistachio cake',
    );
    assert.match(text(), /Suggested correction/);
    await click('suggest');
    assert.match(text(), /Keeping by request/);
    assert.match(text(), /865/);
    await click('unpin', 's6.0');
    assert.match(text(), /11 vases/);
    await click('answer', 0);
    const pin = $('[data-act=pin]').dataset.val;
    await click('pin', pin);
    assert($('[data-act=unpin][data-val="' + pin + '"]'));
    await click('unpin', pin);
    await click('unpin', 's8.3');
    assert.match(text(), /745/);
    log('App — explicit keep instructions, pins, correction of a past input');
    await click('reviewAll');
    assert(sheet.open);
    assert.equal($$('dialog h3').length >= 14, true);
    await click('close');
    assert(!sheet.open);
    assert.deepEqual(folderHash(target), before);
    await click('reviewAll');
    canceled = true;
    await click('apply');
    assert.deepEqual(folderHash(target), before);
    await click('reviewAll');
    await click('apply');
    assert.match(text(), /Verified receipt/);
    assert.notDeepEqual(folderHash(target), before);
    await click('export');
    await click('saveReceipt');
    assert(JSON.parse(fs.readFileSync(path.join(work, 'receipt.json'))).objects);
    await click('reverse');
    await click('reviewAll');
    await click('apply');
    assert.deepEqual(folderHash(target), before);
    await click('receipts');
    assert.equal($$('[data-act=receipt]').length, 2);
    log('App — cancel, authorization, exported evidence and exact reversal');
    await click('demo', 'moving');
    assert.match(text(), /2027-05-21/);
    assert.match(text(), /Van reservation/);
    await click('history');
    await click('moment', '3');
    await click('historic', 's3.0');
    await click('search');
    await submit('The assistant moved the key pickup a week too late');
    await click('select', 0);
    assert.match(text(), /Move date/);
    await click('demo', 'seating');
    assert.match(text(), /Recorded 8 instead of 11/);
    assert.match(text(), /Recorded 4 instead of 16/);
    await click('answer', 0);
    assert.match(text(), /lanterns/);
    await click('answer', 0);
    assert.match(text(), /Ready to review/);
    await click('reviewAll');
    await click('apply');
    assert.equal(JSON.parse(fs.readFileSync(path.join(target, 'Assistant.json'))).tables, 3);
    assert.equal(JSON.parse(fs.readFileSync(path.join(target, 'Rentals.json'))).lanterns, 6);
    log('App — moving date, natural-language ranking and two consecutive model errors');
    await click('demo', 'late');
    assert.match(text(), /Recalculated/);
    assert.match(text(), /Jo is driving/);
    assert.match(text(), /3 edits on hold/);
    const lateBefore = folderHash(target);
    await click('chooseGroups');
    await click('useGroups');
    assert.match(text(), /Ready to review/);
    await click('reviewAll');
    await click('apply');
    assert.match(text(), /Verified receipt/);
    assert.match(fs.readFileSync(path.join(target, 'Welcome.eml'), 'utf8'), /48 neighbors/);
    await click('reverse');
    await click('reviewAll');
    await click('apply');
    assert.deepEqual(folderHash(target), lateBefore);
    log('App — reviewed late proposal after earlier repair, deferred two invalid groups and reversed');
    await click('demo', 'kits');
    assert.match(text(), /How many kits/);
    const clubBefore = folderHash(target);
    await click('options');
    $('#guardAmount').value = '100';
    await click('calculateOptions');
    assert.match(sheet.textContent, /no acceptable outcome/);
    assert(!sheet.querySelector('[data-act=useOption]'));
    await click('close');
    await click('options');
    await click('calculateOptions');
    assert.match(sheet.textContent, /smallest allowed increase/);
    assert.match(sheet.textContent, /116/);
    await click('useOption');
    await click('reviewAll');
    assert.match(sheet.textContent, /Teacher kits/);
    await click('apply');
    assert.match(text(), /Limit met/);
    assert.equal(JSON.parse(fs.readFileSync(path.join(target, 'Packing.json'))).kits, 24);
    await click('reverse');
    await click('reviewAll');
    await click('apply');
    assert.deepEqual(folderHash(target), clubBefore);
    log('App — infeasible budget, guaranteed adjustment under missing pack size, exact reversal');
    await click('demo', 'passes');
    await click('skipIdentity');
    assert.match(text(), /Which pass belongs to Jess/);
    await click('demo', 'roster');
    assert.match(text(), /Which email belongs to Eli Glass/);
    const rosterBefore = folderHash(target);
    await click('links');
    await click('markAll', 'yes');
    const omit = $('dialog [data-link]');
    assert(omit);
    omit.checked = false;
    await click('setLinks');
    assert.match(text(), /Excluded from this repair/);
    await click('partial');
    await click('reviewAll');
    await click('apply');
    assert.match(text(), /Verified receipt/);
    await click('reverse');
    await click('reviewAll');
    await click('apply');
    assert.deepEqual(rosterBefore, folderHash(target));
    log('App — no-snapshot partial repair and exact reversal');
    nextFolder = path.join(work, 'new folder');
    fs.mkdirSync(nextFolder);
    const file = path.join(nextFolder, 'Test.md');
    fs.writeFileSync(file, 'Venue: <img src=x onerror=alert()> Pine Hall\nNotes: keep\n');
    await click('connect');
    $('#protect').checked = false;
    await click('choose');
    assert(!$('img'));
    assert.match(text(), /Pine Hall/);
    await click('agentWork');
    await click('share');
    const input = $$('dialog [data-share]').find((x) => x.parentElement.textContent.includes('Notes'));
    input.checked = true;
    await click('saveFields');
    const obs = JSON.parse(fs.readFileSync(path.join(work, 'selected.json')));
    assert.equal(obs.fields.length, 1);
    assert.equal(obs.fields[0].observed, 'keep');
    assert(!JSON.stringify(obs).includes('Pine Hall'));
    const packet = {
      schema: 'unwind.proposal/1',
      head: obs.head,
      workspace: obs.workspace,
      actor: 'Local assistant',
      key: 'notes.01',
      writes: [{ target: obs.fields[0].id, expr: 'bring a coat', proposed: 'bring a coat' }],
    };
    await click('agentWork');
    $('#agentPacket').value = JSON.stringify(packet);
    await click('importOffer');
    assert.match(text(), /bring a coat/);
    assert(!fs.readFileSync(file, 'utf8').includes('bring a coat'));
    await click('search');
    log('App — share one selected field, paste proposal and check unchanged source');
    await submit('venue');
    await click('select', 0);
    $('#replacement').value = 'Owl Hall';
    await click('fix');
    await click('reviewAll');
    fs.appendFileSync(file, 'New: after preview\n');
    await click('apply', undefined, true);
    assert($('[role=alert]'));
    assert.match(fs.readFileSync(file, 'utf8'), /Pine Hall/);
    await click('capture');
    $('#momentLabel').value = 'Later edit';
    await click('captureNow');
    assert.equal(supplied.at(-1), 'Later edit');
    $('#watch').checked = true;
    $('#watch').dispatchEvent(new document.defaultView.Event('change', { bubbles: true }));
    fs.appendFileSync(file, 'Watcher: yes\n');
    await poll();
    await settle();
    assert.match(text(), /Saved while open/);
    await click('help');
    assert.match(text(), /Private|Privacy/);
    log('App — new folder, escaped filenames and text, stale consent, explicit and automatic capture');
    nextFolder = path.join(work, 'csv pair');
    fs.mkdirSync(nextFolder);
    fs.writeFileSync(
      path.join(nextFolder, 'List.csv'),
      'Email,Group,Person,Route\na@example.test,T,Asha,1\nb@example.test,T,Brian,2\n',
    );
    fs.writeFileSync(
      path.join(nextFolder, 'Runs.csv'),
      'Batch,Run,Contact address\n9,2,a@example.test\n9,1,b@example.test\n',
    );
    await click('connect');
    $('#protect').checked = false;
    await click('choose');
    await click('tableChooser');
    await click('columns');
    for (const el of $$('[data-mapping]')) {
      const val = el.dataset.mapping === '3' ? 'Run' : '';
      Array.from(el.querySelectorAll('option')).find((opt) => opt.value === val).selected = true;
    }
    await click('useColumns');
    assert.match(text(), /Route ↔ Run/);
    await click('reviewAll');
    await click('apply');
    assert.match(text(), /Verified receipt/);
    assert.match(fs.readFileSync(path.join(target, 'List.csv'), 'utf8'), /b@example.test,T,Asha,1/);
    log('App — mapped differently named columns in reordered exports');
    const untracked = path.join(work, 'Before install');
    fs.mkdirSync(untracked);
    execFileSync('python3', [
      '-B',
      '-c',
      [
        'from tests.test_quotes import install',
        'from pathlib import Path',
        'import sys',
        'install(Path(sys.argv[1]), [(0,0,0),(1,1,1),(2,2,2)])',
      ].join('\n'),
      untracked,
    ]);
    earlier = ['revision-0', 'revision-1'].map((name) => path.join(untracked, name));
    nextFolder = path.join(untracked, 'revision-2');
    const saved = [...earlier, nextFolder].map(folderHash);
    await click('connect');
    $('#protect').checked = false;
    $('#earlier').checked = true;
    $('#earlier').dispatchEvent(new document.defaultView.Event('change', { bubbles: true }));
    $('#copies').value = '2';
    await click('choose');
    assert.match(text(), /Trace the quote/);
    assert.equal($('#desired').value, '16');
    $('#desired').value = '20';
    await click('suggest');
    assert.match(text(), /How was the discount agreed/);
    assert.match(text(), /216\.00/);
    assert.deepEqual([...earlier, nextFolder].map(folderHash), saved);
    await click('answer', 1);
    await click('reviewAll');
    await click('apply');
    assert.match(
      fs.readFileSync(path.join(target, 'Proposal.eml'), 'utf8'),
      /Your 20 posters come to \$216\.00. Collect in room 60/,
    );
    assert.deepEqual(earlier.map(folderHash), saved.slice(0, 2));
    await click('reverse');
    await click('reviewAll');
    await click('apply');
    assert.deepEqual([...earlier, nextFolder].map(folderHash), saved);
    log('App — first launch on three ordinary revisions, new target, approval, exact reversal');
  } finally {
    for (const id of timeouts) clearTimeout(id);
  }
}
function folderHash(folder) {
  return Object.fromEntries(
    fs
      .readdirSync(folder)
      .sort()
      .map((name) => [
        name,
        createHash('sha256')
          .update(fs.readFileSync(path.join(folder, name)))
          .digest('hex'),
      ]),
  );
}
try {
  await render(true);
  await render(false);
  console.log('UI_FLOW_OK', useCore ? 'packaged' : 'source');
} finally {
  engine.stdin.end();
}
