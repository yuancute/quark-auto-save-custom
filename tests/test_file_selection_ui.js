const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const html = fs.readFileSync(process.env.QAS_INDEX_HTML || require("node:path").resolve(__dirname, "../overlay/app/templates/index.html"), 'utf8');
const source = html.match(/<script>\s*([\s\S]*?)<\/script>/g).map(item => item.replace(/^<script>\s*/, "").replace(/<\/script>$/, "").trim()).find(item => item.includes("var app = new Vue"));
const embedded = html.match(/<script>\s*([\s\S]*?)<\/script>/g)
  .map(item => item.replace(/^<script>\s*/, '').replace(/<\/script>$/, '').trim())
  .find(item => item.includes('var app = new Vue'));
assert.equal(embedded, source.trim());
assert.ok(html.includes('@click.stop @change="setTransferFileSelected(file, $event.target.checked)"'));

const clone = value => JSON.parse(JSON.stringify(value));
const equal = (actual, expected) => assert.deepEqual(clone(actual), expected);
const videoRule = { pattern: '^.*\\.mkv$', replace: '' };
const episodeRule = { pattern: '^.*\\.mkv$', replace: '{TASKNAME}.{SEASON}{EPISODE}.{EXT}' };
const advice = { key: '$TV_NUMBER', label: '数字集数', definition: episodeRule, preview: [] };
const videoAdvice = { key: '$VIDEO_FILES', label: '保留原名', definition: videoRule, preview: [] };
const files = [
  { fid: 'extras', file_name: 'Extras', dir: true, updated_at: 15 },
  { fid: 'cn01', file_name: '01.国语.mkv', dir: false, updated_at: 14 },
  { fid: 'en01', file_name: '01.英语.mkv', dir: false, updated_at: 13 },
  { fid: 'cn02', file_name: '02.国语.mkv', dir: false, updated_at: 12 },
  { fid: 'en02', file_name: '02.英语.mkv', dir: false, updated_at: 11 },
];

function deferred() {
  let resolve;
  const promise = new Promise(res => { resolve = res; });
  return { promise, resolve };
}

function fixture() {
  let options;
  const calls = [], events = {}, messages = [];
  function Vue(config) { options = config; }
  Vue.set = (target, key, value) => { target[key] = value; };
  const context = vm.createContext({
    Vue,
    axios: {
      post(url, data) { const pending = deferred(); calls.push({ url, data: clone(data), ...pending }); return pending.promise; },
      get(url) { const pending = deferred(); calls.push({ url, ...pending }); return pending.promise; },
    },
    document: { getElementById() {}, addEventListener() {} },
    window: { innerWidth: 1200, addEventListener() {}, removeEventListener() {} },
    console: { error() {}, log() {} }, setTimeout() {},
    $: selector => {
      const element = {
        on(event, handler) { events[selector + ':' + event] = handler; return element; },
        off() { return element; }, tooltip() {}, collapse() { return element; },
        modal(action) { if (action === 'hide') events['#fileSelectModal:hide.bs.modal.regex']?.(); return element; },
      };
      return element;
    },
  });
  vm.runInContext(source, context);
  const app = clone(options.data);
  Object.entries(options.methods).forEach(([key, method]) => { app[key] = method.bind(app); });
  Object.entries(options.computed).forEach(([key, getter]) => {
    Object.defineProperty(app, key, { get: () => getter.call(app) });
  });
  app.$set = Vue.set;
  app.$delete = (target, key) => { delete target[key]; };
  app.$nextTick = callback => callback();
  app.showToast = (...args) => messages.push(args);
  app.fetchData = app.loadRegexCatalog = app.checkNewVersion = () => {};
  options.mounted.call(app);
  app.regexPresets = [
    { key: '$TV_NUMBER', label: '数字集数', group: '剧集', ...episodeRule },
    { key: '$VIDEO_FILES', label: '保留原名', group: '媒体筛选', ...videoRule },
  ];
  app.formData.magic_regex = {};
  app.formData.tasklist = [
    { taskname: '示例', pattern: '$TV_NUMBER', replace: '', shareurl: 'https://pan.quark.cn/s/abc#/list/share/folder',
      savepath: '/NAS/儿童/示例', enddate: '2099-01-15' },
    { taskname: '其他任务', pattern: '$TV_NUMBER', replace: '', shareurl: 'https://pan.quark.cn/s/def#/list/share/other',
      savepath: '/NAS/儿童/其他任务', selected_fids: ['other-file'] },
  ];
  Object.assign(app.fileSelect, { index: 0, selectShare: true, selectDir: true, previewRegex: false, isOpen: true,
    shareurl: app.formData.tasklist[0].shareurl, fileList: clone(files), sourceFileList: clone(files) });
  return { app, calls, messages, close: () => events['#fileSelectModal:hide.bs.modal.regex']() };
}

function reply(call, data) { call.resolve({ data: { success: true, data: clone(data) } }); }
async function flush() { for (let i = 0; i < 8; i++) await Promise.resolve(); }
function replyPreview(call) {
  reply(call, { collision: false, preview: call.data.files.map(file => ({ file_name: file.file_name, matched: true, file_name_re: file.file_name })) });
}
async function settleChange(pending, calls, start, response = advice) {
  reply(calls[start], response);
  await flush();
  assert.equal(calls[start + 1].url, '/regex_preview');
  replyPreview(calls[start + 1]);
  await pending;
}
const tests = [];
function test(name, run) { tests.push({ name, run }); }

test('searching Mandarin leaves the default transfer range unchanged', () => {
  const { app } = fixture();
  app.fileSelect.filenameFilter = '国语';
  equal(app.visibleFileList.map(file => file.fid), ['cn01', 'cn02']);
  assert.equal(app.effectiveRegexFiles().length, files.length);
  assert.equal(app.fileSelect.selectedFids.length, 0);
});

test('bulk selection selects only the visible files and filters advice and preview', async () => {
  const { app, calls } = fixture();
  app.fileSelect.filenameFilter = '国语';
  const pending = app.selectVisibleTransferFiles();
  equal(app.fileSelect.selectedFids, ['cn01', 'cn02']);
  equal(calls[0].data.files.map(file => file.fid), ['cn01', 'cn02']);
  assert.equal(app.formData.tasklist[0].selected_fids, undefined);
  await settleChange(pending, calls, 0);
  equal(calls[1].data.files.map(file => file.fid), ['cn01', 'cn02']);
});

test('bulk selection preserves files already checked outside the search', async () => {
  const { app, calls } = fixture();
  app.fileSelect.selectedFids = ['en01'];
  app.fileSelect.filenameFilter = '国语';
  const pending = app.selectVisibleTransferFiles();
  equal(app.fileSelect.selectedFids, ['en01', 'cn01', 'cn02']);
  await settleChange(pending, calls, 0);
});

test('clearing the draft restores all files even while the list is filtered', async () => {
  const { app, calls } = fixture();
  app.fileSelect.selectedFids = ['cn01'];
  app.fileSelect.filenameFilter = '国语';
  const pending = app.clearTransferFileSelection();
  assert.equal(app.fileSelect.selectedFids.length, 0);
  assert.equal(calls[0].data.files.length, files.length);
  await settleChange(pending, calls, 0, videoAdvice);
});

test('confirming stores the selection without changing another task or expiry', async () => {
  const { app, calls } = fixture();
  const other = clone(app.formData.tasklist[1]);
  app.fileSelect.selectedFids = ['cn01', 'cn02'];
  const pending = app.selectCurrentFolder();
  assert.equal(app.formData.tasklist[0].selected_fids, undefined);
  reply(calls[0], advice);
  await pending;
  equal(app.formData.tasklist[0].selected_fids, ['cn01', 'cn02']);
  assert.equal(app.formData.tasklist[0].enddate, '2099-01-15');
  equal(app.formData.tasklist[1], other);
  assert.equal(app.fileSelect.isOpen, false);
});

test('saved selections are restored when reopening the same source directory', async () => {
  const { app, calls } = fixture();
  app.formData.tasklist[0].selected_fids = ['cn01'];
  app.showShareSelect(0);
  equal(app.fileSelect.selectedFids, ['cn01']);
  equal(calls[0].data.task.selected_fids, ['cn01']);
  reply(calls[0], { list: files, paths: [], stoken: 'fixture' });
  await flush();
  reply(calls[1], advice);
  await flush();
});

test('canceling discards checkbox drafts and late advice', async () => {
  const { app, calls, close } = fixture();
  const before = clone(app.formData.tasklist);
  const pending = app.setTransferFileSelected(app.fileSelect.fileList[1], true);
  close();
  reply(calls[0], advice);
  await pending;
  equal(app.formData.tasklist, before);
  assert.equal(app.fileSelect.selectedFids.length, 0);
  assert.equal(calls.length, 1);
});

test('switching directory resets the draft and ignores a pending confirmation', async () => {
  const { app, calls } = fixture();
  const before = clone(app.formData.tasklist[0]);
  app.fileSelect.selectedFids = ['cn01'];
  const pending = app.selectCurrentFolder();
  app.navigateTo('newfolder', '新目录');
  assert.equal(app.fileSelect.selectedFids.length, 0);
  equal(calls[1].data.task.selected_fids, []);
  reply(calls[0], advice);
  await pending;
  equal(app.formData.tasklist[0], before);
});

test('switching tasks restores that task selection without cross-task edits', () => {
  const { app, calls } = fixture();
  app.fileSelect.selectedFids = ['cn01'];
  const before = clone(app.formData.tasklist[0]);
  app.showShareSelect(1);
  equal(app.fileSelect.selectedFids, ['other-file']);
  equal(calls[0].data.task.selected_fids, ['other-file']);
  equal(app.formData.tasklist[0], before);
});

test('rapid checkbox changes reject stale results and keep the latest subset', async () => {
  const { app, calls } = fixture();
  const first = app.setTransferFileSelected(app.fileSelect.fileList[1], true);
  const second = app.setTransferFileSelected(app.fileSelect.fileList[3], true);
  reply(calls[0], videoAdvice);
  await first;
  assert.equal(app.fileSelect.regexAdvice, null);
  reply(calls[1], advice);
  await flush();
  assert.equal(app.fileSelect.regexAdvice.key, '$TV_NUMBER');
  equal(calls[2].data.files.map(file => file.fid), ['cn01', 'cn02']);
  replyPreview(calls[2]);
  await second;
});

test('missing persisted files retain a nonempty restriction until explicitly cleared', async () => {
  const { app } = fixture();
  app.formData.tasklist[0].selected_fids = ['removed'];
  app.resetTransferFileDraft();
  equal(app.missingSelectedFids, ['removed']);
  assert.equal(app.effectiveRegexFiles().length, 0);
  app.fileSelect.autoRegex = false;
  await app.selectCurrentFolder();
  equal(app.formData.tasklist[0].selected_fids, ['removed']);
});

test('sorting does not change selected identities or the starting-file boundary', () => {
  const { app } = fixture();
  app.formData.tasklist[0].startfid = 'en01';
  app.fileSelect.selectedFids = ['cn01', 'cn02'];
  app.sortFileList('file_name', 'desc');
  equal(app.effectiveRegexFiles().map(file => file.fid), ['cn01']);
  equal(app.fileSelect.selectedFids, ['cn01', 'cn02']);
});

test('checkbox editing is disabled in destination, preview and starting-file modes', async () => {
  for (const mode of [{ selectShare: false }, { previewRegex: true }, { selectDir: false }]) {
    const { app, calls } = fixture();
    Object.assign(app.fileSelect, mode);
    assert.equal(app.canSelectTransferFiles, false);
    await app.setTransferFileSelected(app.fileSelect.fileList[1], true);
    assert.equal(calls.length, 0);
    assert.equal(app.fileSelect.selectedFids.length, 0);
  }
});

test('editing the share source clears its old selection', () => {
  const { app } = fixture();
  const task = app.formData.tasklist[0];
  task.selected_fids = ['cn01'];
  app.rememberShareurl(task);
  task.shareurl = 'https://pan.quark.cn/s/newshare';
  app.changeShareurl(task);
  equal(task.selected_fids, []);
});

test('changing only the extraction password preserves selected source identities', () => {
  const { app } = fixture();
  const task = app.formData.tasklist[0];
  task.selected_fids = ['cn01'];
  app.rememberShareurl(task);
  task.shareurl = 'https://pan.quark.cn/s/abc?pwd=fixture#/list/share/folder';
  app.changeShareurl(task);
  equal(task.selected_fids, ['cn01']);
});

test('selecting both language variants uses the existing collision-safe advice', async () => {
  const { app, calls } = fixture();
  app.fileSelect.selectedFids = ['cn01', 'en01'];
  const pending = app.selectCurrentFolder();
  reply(calls[0], videoAdvice);
  await pending;
  assert.equal(app.formData.tasklist[0].pattern, '$VIDEO_FILES');
  equal(app.formData.tasklist[0].selected_fids, ['cn01', 'en01']);
});

(async () => {
  for (const { name, run } of tests) {
    try { await run(); }
    catch (error) { console.error(name); throw error; }
  }
  console.log(`${tests.length} file selection UI interaction tests passed`);
})().catch(error => { console.error(error); process.exitCode = 1; });
