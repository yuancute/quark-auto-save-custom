const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const html = fs.readFileSync(process.env.QAS_INDEX_HTML || require("node:path").resolve(__dirname, "../overlay/app/templates/index.html"), 'utf8');
const source = html.match(/<script>\s*([\s\S]*?)<\/script>/g).map(item => item.replace(/^<script>\s*/, "").replace(/<\/script>$/, "").trim()).find(item => item.includes("var app = new Vue"));
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/g)
  .map(item => item.replace(/^<script>\s*/, '').replace(/<\/script>$/, '').trim())
  .find(item => item.includes('var app = new Vue'));
assert.equal(script, source.trim(), 'deployed HTML must contain the verified JavaScript');

const presets = [
  { key: '$TV_EPISODE', label: 'E / EP 集数', group: '剧集', pattern: '^E.*', replace: '{TASKNAME}.{SEASON}{EPISODE}.{EXT}' },
  { key: '$VIDEO_FILES', label: '视频文件（保留原名）', group: '媒体筛选', pattern: '^.*\\.mkv$', replace: '' },
];
const advice = { key: '$TV_EPISODE', label: 'E / EP 集数', definition: { pattern: presets[0].pattern, replace: presets[0].replace }, preview: [] };
const clone = value => JSON.parse(JSON.stringify(value));

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function fixture() {
  let options;
  const calls = [], events = {}, modalActions = [], inputs = {}, messages = [];
  function Vue(config) { options = config; }
  Vue.set = (target, key, value) => { target[key] = value; };
  const context = vm.createContext({
    Vue,
    axios: {
      post(url, data) { const pending = deferred(); calls.push({ url, data: clone(data), ...pending }); return pending.promise; },
      get(url) { const pending = deferred(); calls.push({ url, ...pending }); return pending.promise; },
    },
    document: { getElementById: id => inputs[id], addEventListener() {} },
    window: { innerWidth: 1200, addEventListener() {}, removeEventListener() {} },
    console: { error() {}, log() {} },
    setTimeout() {},
    $: selector => {
      const element = {
        on(event, handler) { events[selector + ':' + event] = handler; return element; },
        off() { return element; }, tooltip() {}, collapse() { return element; },
        modal(action) {
          modalActions.push(action);
          if (action === 'hide') events['#fileSelectModal:hide.bs.modal.regex']?.();
          return element;
        },
      };
      return element;
    },
  });
  vm.runInContext(source, context);
  const app = clone(options.data);
  for (const [key, method] of Object.entries(options.methods)) app[key] = method.bind(app);
  app.$set = Vue.set;
  app.$delete = (target, key) => { delete target[key]; };
  app.$nextTick = callback => callback();
  app.showToast = (...args) => messages.push(args);
  app.fetchData = app.loadRegexCatalog = app.checkNewVersion = () => {};
  options.mounted.call(app);
  app.loadRegexCatalog = options.methods.loadRegexCatalog.bind(app);
  app.regexPresets = clone(presets);
  app.formData.magic_regex = { '$TV_REGEX': { pattern: 'legacy', replace: 'legacy' } };
  app.formData.tasklist = [
    { taskname: '小城良方', pattern: '$TV_REGEX', replace: '', shareurl: 'https://pan.quark.cn/s/abc', savepath: '/NAS/电视剧/小城良方', enddate: '2026-10-13' },
    { taskname: '其他任务', pattern: '$TV_REGEX', replace: '', shareurl: 'https://pan.quark.cn/s/def', savepath: '/NAS/电视剧/其他任务' },
  ];
  Object.assign(app.fileSelect, { index: 0, isOpen: true, shareurl: 'https://pan.quark.cn/s/abc#/list/share/folder', fileList: [
    { fid: 'one', file_name: 'E29.mkv', dir: false },
    { fid: 'two', file_name: 'E28.mkv', dir: false },
    { fid: 'dir', file_name: 'Extras', dir: true },
  ] });
  return { app, calls, messages, modalActions, inputs, options, close: () => events['#fileSelectModal:hide.bs.modal.regex']() };
}

function reply(call, data) { call.resolve({ data: { success: true, data: clone(data) } }); }
async function flush() { for (let i = 0; i < 6; i++) await Promise.resolve(); }
const tests = [];
function test(name, run) { tests.push({ name, run }); }

test('preset selection preserves customized definitions and offers their labels', () => {
  const { app, options } = fixture();
  const custom = { pattern: 'custom', replace: 'custom-replace' };
  app.formData.magic_regex.$TV_EPISODE = custom;
  assert.equal(app.selectRegexPreset(app.formData.tasklist[0], '$TV_EPISODE'), true);
  assert.equal(app.formData.magic_regex.$TV_EPISODE, custom);
  assert.equal(app.formData.tasklist[0].replace, '');
  const groups = options.computed.regexOptionGroups.call(app);
  assert.ok(groups[0].options[0].label.includes('已自定义'));
  assert.equal(app.selectRegexPreset(app.formData.tasklist[0], '$UNKNOWN'), false);
});

test('custom expressions and replacement recipes default to manual selection', () => {
  const { app } = fixture();
  assert.equal(app.defaultAutoRegex({ pattern: '', replace: '' }), true);
  assert.equal(app.defaultAutoRegex({ pattern: '^custom', replace: '' }), false);
  assert.equal(app.defaultAutoRegex({ pattern: '$TV_EPISODE', replace: '{STEM}' }), false);
  app.formData.magic_regex.$TV_EPISODE = { pattern: 'custom', replace: '' };
  assert.equal(app.defaultAutoRegex({ pattern: '$TV_EPISODE', replace: '' }), false);
});

test('browsing filenames shows advice without changing a task', async () => {
  const { app, calls } = fixture();
  const before = clone(app.formData.tasklist);
  const pending = app.requestRegexAdvice();
  reply(calls[0], advice);
  await pending;
  assert.deepEqual(app.formData.tasklist, before);
  assert.equal(app.fileSelect.regexAdvice.key, '$TV_EPISODE');
});

test('confirmed folder selection waits for and applies automatic advice', async () => {
  const { app, calls, modalActions } = fixture();
  const other = clone(app.formData.tasklist[1]);
  const pending = app.selectCurrentFolder();
  assert.equal(app.formData.tasklist[0].pattern, '$TV_REGEX');
  assert.equal(app.fileSelect.selectionBusy, true);
  reply(calls[0], advice);
  await pending;
  assert.equal(app.formData.tasklist[0].pattern, '$TV_EPISODE');
  assert.equal(app.formData.tasklist[0].shareurl, 'https://pan.quark.cn/s/abc#/list/share/folder');
  assert.equal(app.formData.tasklist[0].enddate, '2026-10-13');
  assert.deepEqual(app.formData.tasklist[1], other);
  assert.ok(modalActions.includes('hide'));
  assert.equal(app.fileSelect.selectionBusy, false);
});

test('disabling automatic selection keeps manual rules while selecting a folder', async () => {
  const { app, calls } = fixture();
  app.fileSelect.autoRegex = false;
  app.formData.tasklist[0].pattern = '^custom';
  app.formData.tasklist[0].replace = '{STEM}';
  await app.selectCurrentFolder();
  assert.equal(calls.length, 0);
  assert.equal(app.formData.tasklist[0].pattern, '^custom');
  assert.equal(app.formData.tasklist[0].replace, '{STEM}');
});

test('starting-file selection checks the whole directory before applying a preset', async () => {
  const { app, calls } = fixture();
  const pending = app.selectStartFid('one');
  assert.equal(calls[0].data.files.length, 3);
  assert.equal(app.formData.tasklist[0].startfid, undefined);
  reply(calls[0], { ...advice, key: '$VIDEO_FILES', label: '保留原名', definition: { pattern: presets[1].pattern, replace: '' } });
  await pending;
  assert.equal(app.formData.tasklist[0].startfid, 'one');
  assert.equal(app.formData.tasklist[0].pattern, '$VIDEO_FILES');
});

test('folders cannot be chosen as starting files', async () => {
  const { app, calls } = fixture();
  await app.selectStartFid('dir');
  assert.equal(calls.length, 0);
  assert.equal(app.formData.tasklist[0].startfid, undefined);
});

test('failed detection retains the rule and still confirms the selected folder', async () => {
  const { app, calls, messages } = fixture();
  const pending = app.selectCurrentFolder();
  reply(calls[0], { key: null, reason: '未知格式', preview: [] });
  await pending;
  assert.equal(app.formData.tasklist[0].pattern, '$TV_REGEX');
  assert.equal(app.fileSelect.isOpen, false);
  assert.ok(messages.some(item => item[1] === 'warning'));
});

test('canceling selection discards a pending reply without editing the task', async () => {
  const { app, calls, close } = fixture();
  const before = clone(app.formData.tasklist);
  const pending = app.selectStartFid('one');
  close();
  reply(calls[0], advice);
  await pending;
  assert.deepEqual(app.formData.tasklist, before);
  assert.equal(app.fileSelect.selectionBusy, false);
  assert.equal(app.fileSelect.regexLoading, false);
});

test('navigating during a pending selection releases controls and rejects the old choice', async () => {
  const { app, calls } = fixture();
  const before = clone(app.formData.tasklist[0]);
  const pending = app.selectCurrentFolder();
  app.navigateTo('newfolder', '新目录');
  assert.equal(app.fileSelect.selectionBusy, false);
  assert.equal(app.fileSelect.regexLoading, false);
  assert.equal(calls[1].url, '/get_share_detail');
  reply(calls[0], advice);
  await pending;
  assert.deepEqual(app.formData.tasklist[0], before);
  reply(calls[1], { list: [{ file_name: 'E01.mkv', dir: false, fid: 'new' }], paths: [], stoken: 'test' });
  await flush();
  reply(calls[2], advice);
  await flush();
  const next = app.selectCurrentFolder();
  reply(calls[3], advice);
  await next;
  assert.equal(app.formData.tasklist[0].pattern, '$TV_EPISODE');
});

test('switching tasks discards advice addressed to the earlier task', async () => {
  const { app, calls } = fixture();
  const before = clone(app.formData.tasklist);
  const pending = app.selectStartFid('one');
  app.showShareSelect(1);
  reply(calls[0], advice);
  await pending;
  assert.deepEqual(app.formData.tasklist, before);
  assert.equal(app.fileSelect.selectionBusy, false);
});

test('editing a rule while detection is pending keeps the edit', async () => {
  const { app, calls } = fixture();
  const pending = app.selectCurrentFolder();
  app.formData.tasklist[0].pattern = '^manual';
  reply(calls[0], advice);
  await pending;
  assert.equal(app.formData.tasklist[0].pattern, '^manual');
});

test('changing preset definitions discards advice computed from older definitions', async () => {
  const { app, calls } = fixture();
  const pending = app.requestRegexAdvice();
  app.formData.magic_regex.$TV_EPISODE = { pattern: 'changed', replace: '' };
  reply(calls[0], advice);
  assert.equal(await pending, null);
  assert.equal(app.fileSelect.regexAdvice, null);
});

test('out-of-order detection replies retain the latest advice', async () => {
  const { app, calls } = fixture();
  const older = app.requestRegexAdvice();
  const newer = app.requestRegexAdvice();
  reply(calls[1], { ...advice, label: '最新' });
  await newer;
  reply(calls[0], { ...advice, label: '旧结果' });
  await older;
  assert.equal(app.fileSelect.regexAdvice.label, '最新');
});

test('local preview updates matching files and reports collisions', async () => {
  const { app, calls, messages } = fixture();
  app.fileSelect.fileList[0].file_name_saved = 'old.mkv';
  const pending = app.previewCurrentRegex();
  reply(calls[0], { preview: [
    { file_name: 'E29.mkv', matched: true, file_name_re: '小城良方.S01E29.mkv' },
    { file_name: 'E28.mkv', matched: false, file_name_re: null },
  ], collision: true });
  await pending;
  assert.equal(app.fileSelect.fileList[0].file_name_re, '小城良方.S01E29.mkv');
  assert.equal(app.fileSelect.fileList[0].file_name_saved, undefined);
  assert.equal(app.fileSelect.fileList[1].file_name_re, undefined);
  assert.ok(messages.some(item => item[0].includes('重名')));
});

test('closed previews cannot update filenames or show a stale error', async () => {
  const { app, calls, close, messages } = fixture();
  const pending = app.previewCurrentRegex();
  close();
  calls[0].reject(new Error('late error'));
  await pending;
  assert.equal(messages.length, 0);
  assert.equal(app.fileSelect.regexLoading, false);
});

test('variable insertion replaces the selected text and restores the cursor', () => {
  const { app, inputs } = fixture();
  const task = app.formData.tasklist[0];
  task.replace = 'prefix.OLD.suffix';
  inputs.taskReplace_0 = { selectionStart: 7, selectionEnd: 10, focus() {}, setSelectionRange(start, end) { this.range = [start, end]; } };
  const event = { target: { value: '{EPISODE}' } };
  app.insertRegexVariable(task, event, 0);
  assert.equal(task.replace, 'prefix.{EPISODE}.suffix');
  assert.deepEqual(inputs.taskReplace_0.range, [16, 16]);
  assert.equal(event.target.value, '');
});

test('inserting a token into an empty replacement keeps the preset recipe', () => {
  const { app } = fixture();
  const task = app.formData.tasklist[0];
  app.selectRegexPreset(task, '$TV_EPISODE');
  app.insertRegexVariable(task, { target: { value: '{RESOLUTION}' } }, 0);
  assert.equal(task.replace, presets[0].replace + '{RESOLUTION}');
});

test('the catalog populates both dropdowns from the authenticated endpoint', async () => {
  const { app, calls } = fixture();
  const pending = app.loadRegexCatalog();
  assert.equal(calls[0].url, '/regex_presets');
  reply(calls[0], { presets, variables: [{ key: '{EPISODE}', label: '集号' }] });
  await pending;
  assert.equal(app.regexVariables[0].key, '{EPISODE}');
  assert.equal(app.regexPresets.length, 2);
});

(async () => {
  for (const { name, run } of tests) {
    try { await run(); }
    catch (error) { error.message = name + ': ' + error.message; throw error; }
  }
  console.log(`${tests.length} regex UI interaction tests passed`);
})().catch(error => { console.error(error); process.exitCode = 1; });
