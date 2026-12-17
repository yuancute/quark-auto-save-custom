const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(
  process.env.QAS_INDEX_HTML || path.resolve(__dirname, '../overlay/app/templates/index.html'),
  'utf8'
);
const source = html
  .match(/<script>\s*([\s\S]*?)<\/script>/g)
  .map(item => item.replace(/^<script>\s*/, '').replace(/<\/script>$/, '').trim())
  .find(item => item.includes('var app = new Vue'));

const clone = value => JSON.parse(JSON.stringify(value));

function deferred() {
  let resolve;
  const promise = new Promise(res => { resolve = res; });
  return { promise, resolve };
}

function fixture() {
  let options;
  const calls = [];
  const events = {};
  const messages = [];
  const runCalls = [];
  const timers = [];
  function Vue(config) { options = config; }
  Vue.set = (target, key, value) => { target[key] = value; };
  const context = vm.createContext({
    Vue,
    axios: {
      post(url, data) {
        const pending = deferred();
        calls.push({ url, data: clone(data), ...pending });
        return pending.promise;
      },
      get(url) {
        const pending = deferred();
        calls.push({ url, ...pending });
        return pending.promise;
      },
    },
    document: { getElementById() {}, addEventListener() {} },
    window: { innerWidth: 1200, addEventListener() {}, removeEventListener() {} },
    console: { error() {}, log() {} },
    setTimeout(fn) { timers.push(fn); },
    $: selector => {
      const element = {
        on(event, handler) { events[selector + ':' + event] = handler; return element; },
        off() { return element; },
        tooltip() {},
        collapse() { return element; },
        modal(action) {
          if (action === 'hide') events[selector + ':hide.bs.modal.regex']?.();
          return element;
        },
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
  app.$nextTick = cb => cb();
  app.showToast = (...args) => messages.push(args);
  app.fetchData = app.loadRegexCatalog = app.checkNewVersion = () => {};
  app.runScriptNow = (index) => { runCalls.push(index); };
  options.mounted.call(app);
  app.regexPresets = [
    { key: '$TV_EPISODE', label: 'E / EP 集数', group: '剧集', pattern: '^.*E(\\d+).*\\.mkv$', replace: '{TASKNAME}.{SEASON}{EPISODE}.{EXT}' },
  ];
  return {
    app, calls, messages, runCalls, timers,
    closeModal: () => events['#fileSelectModal:hide.bs.modal.regex']?.(),
  };
}

function reply(call, data) {
  call.resolve({ data: { success: true, message: 'ok', data: clone(data) } });
}

async function flush() {
  for (let i = 0; i < 10; i++) await Promise.resolve();
}

const tests = [];
function test(name, fn) { tests.push({ name, fn }); }

test('quickSelectShareLanguage updates task lang_prefer and previews both files and folders', async () => {
  const { app, calls } = fixture();
  app.formData.tasklist = [
    {
      taskname: '动漫', pattern: '$TV_EPISODE', replace: '', shareurl: 'https://pan.quark.cn/s/abc',
      savepath: '/NAS/动漫/动漫', lang_prefer: '', exclude_extras: true, organize_seasons: true, recursive_rename: true,
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    shareurl: 'https://pan.quark.cn/s/abc',
    fileList: [
      { fid: 'd1', file_name: '国语版', dir: true },
      { fid: 'd2', file_name: '日语版', dir: true },
      { fid: 'f1', file_name: 'E01.国语.mkv', dir: false },
      { fid: 'f2', file_name: 'E01.日语.mkv', dir: false },
    ],
    sourceFileList: [
      { fid: 'd1', file_name: '国语版', dir: true },
      { fid: 'd2', file_name: '日语版', dir: true },
      { fid: 'f1', file_name: 'E01.国语.mkv', dir: false },
      { fid: 'f2', file_name: 'E01.日语.mkv', dir: false },
    ],
  });

  const pending = app.quickSelectShareLanguage('mandarin');
  assert.equal(app.formData.tasklist[0].lang_prefer, 'mandarin');
  assert.equal(calls[0].url, '/regex_recommend');
  assert.equal(calls[0].data.task.lang_prefer, 'mandarin');
  reply(calls[0], { key: '$TV_EPISODE', label: 'E / EP 集数', definition: { pattern: '^.*$', replace: '' }, preview: [], detected_languages: ['mandarin', 'japanese'] });
  await flush();
  assert.equal(calls[1].url, '/regex_preview');
  reply(calls[1], {
    collision: false,
    detected_languages: ['mandarin', 'japanese'],
    preview: [
      { file_name: 'E01.国语.mkv', matched: true, file_name_re: '动漫.S01E01.mkv' },
      { file_name: 'E01.日语.mkv', matched: false, file_name_re: null, filtered: true },
    ],
    dir_preview: [
      { file_name: '国语版', matched: true },
      { file_name: '日语版', matched: false },
    ],
  });
  await pending;
  assert.equal(app.fileSelect.fileList[0].file_name_re, '国语版');
  assert.equal(app.filePreviewText(app.fileSelect.fileList[0]), '将进入子目录');
  assert.equal(app.fileSelect.fileList[1].file_name_re, undefined);
  assert.equal(app.filePreviewText(app.fileSelect.fileList[1]), '已跳过');
  assert.equal(app.filePreviewText(app.fileSelect.fileList[2]), '动漫.S01E01.mkv');
  assert.equal(app.filePreviewText(app.fileSelect.fileList[3]), '已跳过');
});

test('selectCurrentFolderAndRun saves config and immediately runs the task without leaving draft removed', async () => {
  const { app, calls, runCalls } = fixture();
  app.formData.tasklist = [
    {
      taskname: '庆余年', pattern: '$TV_REGEX', replace: '', shareurl: 'https://pan.quark.cn/s/qyn',
      savepath: '/NAS/电视剧/庆余年', lang_prefer: 'mandarin', exclude_extras: true, organize_seasons: true, recursive_rename: true,
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    fromQuickTask: true, quickTaskConfirmed: false, quickTaskDraftIndex: 0,
    shareurl: 'https://pan.quark.cn/s/qyn#/list/share/sub1',
    fileList: [{ fid: 'f1', file_name: 'E01.mkv', dir: false }],
    sourceFileList: [{ fid: 'f1', file_name: 'E01.mkv', dir: false }],
  });

  const pending = app.selectCurrentFolderAndRun();
  assert.equal(calls[0].url, '/regex_recommend');
  reply(calls[0], { key: '$TV_EPISODE', label: 'E / EP 集数', definition: { pattern: '^.*E(\\d+).*\\.mkv$', replace: '{TASKNAME}.{SEASON}{EPISODE}.{EXT}' }, preview: [] });
  await flush();
  assert.equal(calls[1].url, '/update');
  reply(calls[1], {});
  await pending;

  assert.equal(app.formData.tasklist.length, 1);
  assert.equal(app.formData.tasklist[0].shareurl, 'https://pan.quark.cn/s/qyn#/list/share/sub1');
  assert.equal(app.formData.tasklist[0].pattern, '$TV_EPISODE');
  assert.deepEqual(runCalls, [0]);
});

test('closing fileSelectModal without confirming rolls back unconfirmed quickTask draft', () => {
  const { app, timers, closeModal } = fixture();
  app.quickTask.name = '未确认草稿';
  app.quickTask.type = '电视剧';
  app.quickTask.shareurl = 'https://pan.quark.cn/s/draft';
  app.createQuickTaskAndSelectShare();
  assert.equal(app.formData.tasklist.length, 1);
  // Execute delayed openShareSelect callback
  timers.forEach(fn => fn());
  assert.equal(app.fileSelect.fromQuickTask, true);
  assert.equal(app.fileSelect.quickTaskDraftIndex, 0);
  // User cancels modal via close button
  closeModal();
  assert.equal(app.formData.tasklist.length, 0);
});

test('createQuickTaskAndSaveRun creates smart task, saves, and runs immediately', async () => {
  const { app, calls, runCalls } = fixture();
  app.quickTask.name = '柯南';
  app.quickTask.type = '动漫';
  app.quickTask.lang_prefer = 'mandarin';
  app.quickTask.shareurl = 'https://pan.quark.cn/s/conan';
  app.quickTask.sync = true;
  app.quickTask.exclude_extras = true;
  app.quickTask.organize_seasons = true;

  const pending = app.createQuickTaskAndSaveRun();
  assert.equal(app.formData.tasklist.length, 1);
  assert.equal(app.formData.tasklist[0].lang_prefer, 'mandarin');
  assert.equal(app.formData.tasklist[0].organize_seasons, true);
  assert.equal(calls[0].url, '/update');
  reply(calls[0], {});
  await pending;
  assert.deepEqual(runCalls, [0]);
});

test('dirs_only advice does not emit scary warning toast on folder confirm', async () => {
  const { app, calls, messages } = fixture();
  app.formData.tasklist = [
    {
      taskname: '多季剧', pattern: '$TV_REGEX', replace: '', shareurl: 'https://pan.quark.cn/s/multi',
      savepath: '/NAS/电视剧/多季剧', organize_seasons: true, recursive_rename: true,
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    shareurl: 'https://pan.quark.cn/s/multi',
    fileList: [{ fid: 's1', file_name: '第一季', dir: true }, { fid: 's2', file_name: '第二季', dir: true }],
    sourceFileList: [{ fid: 's1', file_name: '第一季', dir: true }, { fid: 's2', file_name: '第二季', dir: true }],
  });

  const pending = app.selectCurrentFolder();
  reply(calls[0], { key: null, dirs_only: true, reason: '当前目录含子文件夹', preview: [] });
  await pending;
  assert.equal(messages.filter(m => m[1] === 'warning').length, 0);
});

test('openTransferPlanPreview fetches Quark & NAS landing paths and merges recursive detected_languages', async () => {
  const { app, calls } = fixture();
  app.languageOptions = [
    { key: 'mandarin', label: '国语' },
    { key: 'cantonese', label: '粤语' },
    { key: 'japanese', label: '日语' },
  ];
  app.formData.tasklist = [
    {
      taskname: '测试剧', pattern: '$TV_AUTO', replace: '', shareurl: 'https://pan.quark.cn/s/plan1',
      savepath: '/NAS/电视剧/测试剧', lang_prefer: '', exclude_extras: true, organize_seasons: true, recursive_rename: true,
      addition: { alist_sync: { enable: true, save_path: '/电视剧/测试剧' } },
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    shareurl: 'https://pan.quark.cn/s/plan1',
    detectedLanguages: [],
  });

  const pending = app.openTransferPlanPreview();
  assert.equal(app.fileSelect.activeView, 'plan');
  assert.equal(calls[0].url, '/preview_transfer_plan');
  assert.equal(calls[0].data.shareurl, 'https://pan.quark.cn/s/plan1');
  reply(calls[0], {
    stoken: 'stk_1',
    detected_languages: ['mandarin', 'cantonese'],
    items: [
      { type: 'file', source_path: '第一季/国语/E01.mp4', quark_path: '/NAS/电视剧/测试剧/Season 01/测试剧.S01E01.mp4', nas_path: '/NAS/电视剧/测试剧/Season 01/测试剧.S01E01.mp4', status: 'transfer', conflict: false },
    ],
    summary: { transfer_count: 1, skipped_count: 0, dir_skipped_count: 0, conflict_count: 0, has_conflicts: false, alist_enabled: true, nas_mount_known: false, quark_dirs: ['/NAS/电视剧/测试剧/Season 01'], nas_dirs: ['/电视剧/测试剧/Season 01'] },
  });
  await pending;
  assert.equal(app.fileSelect.stoken, 'stk_1');
  assert.deepEqual(app.effectiveDetectedLanguages, ['mandarin', 'cantonese']);
  assert.equal(app.filteredPlanItems.length, 1);
});

test('onSharePresetChange disables autoRegex and refreshes transfer plan preview live on plan tab', async () => {
  const { app, calls } = fixture();
  app.regexPresets.push({ key: '$MEDIA_KEEP', label: '视频 + 字幕（保留原名）', group: '通用', pattern: '^.*$', replace: '' });
  app.formData.tasklist = [
    {
      taskname: '测试剧', pattern: '$TV_EPISODE', replace: 'old', shareurl: 'https://pan.quark.cn/s/plan2',
      savepath: '/NAS/电视剧/测试剧', lang_prefer: '', exclude_extras: true, organize_seasons: true, recursive_rename: true,
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    autoRegex: true, activeView: 'plan',
    shareurl: 'https://pan.quark.cn/s/plan2',
    fileList: [{ fid: 'f1', file_name: 'E01.mkv', dir: false }],
    sourceFileList: [{ fid: 'f1', file_name: 'E01.mkv', dir: false }],
  });

  const pending = app.onSharePresetChange('$MEDIA_KEEP');
  assert.equal(app.fileSelect.autoRegex, false);
  assert.equal(app.formData.tasklist[0].pattern, '$MEDIA_KEEP');
  assert.equal(app.formData.tasklist[0].replace, '');
  assert.deepEqual(calls.map(c => c.url), ['/regex_preview', '/preview_transfer_plan']);
  reply(calls[0], { preview: [], dir_preview: [], collision: false });
  reply(calls[1], { items: [], detected_languages: [], summary: { transfer_count: 0, skipped_count: 0, dir_skipped_count: 0, conflict_count: 0, has_conflicts: false, quark_dirs: [], nas_dirs: [] } });
  await pending;
});

test('confirming from reviewed plan preview preserves exact previewed rule without autoRegex override', async () => {
  const { app, calls, runCalls } = fixture();
  app.formData.tasklist = [
    {
      taskname: '庆余年', pattern: '$TV_EPISODE', replace: '', shareurl: 'https://pan.quark.cn/s/plan3',
      savepath: '/NAS/电视剧/庆余年', lang_prefer: 'mandarin', exclude_extras: true, organize_seasons: true, recursive_rename: true,
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    autoRegex: true, activeView: 'plan',
    planPreview: { items: [], summary: { transfer_count: 1, has_conflicts: false } },
    shareurl: 'https://pan.quark.cn/s/plan3',
    fileList: [{ fid: 'f1', file_name: 'E01.mkv', dir: false }],
    sourceFileList: [{ fid: 'f1', file_name: 'E01.mkv', dir: false }],
  });

  const pending = app.selectCurrentFolderAndRun();
  // Must NOT call /regex_recommend; goes straight to /update
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/update');
  reply(calls[0], {});
  await pending;
  assert.equal(app.formData.tasklist[0].pattern, '$TV_EPISODE');
  assert.deepEqual(runCalls, [0]);
});

test('onShareCategoryChange maps category directly to Quark & NAS folders and refreshes plan preview', async () => {
  const { app, calls } = fixture();
  app.formData.tasklist = [
    {
      taskname: '小猪佩奇', pattern: '$TV_AUTO', replace: '', shareurl: 'https://pan.quark.cn/s/peppa',
      savepath: '/NAS/电视剧/小猪佩奇', lang_prefer: 'mandarin', exclude_extras: true, organize_seasons: true, recursive_rename: true,
      addition: { alist_sync: { enable: true, save_path: '/电视剧/小猪佩奇' } },
    },
  ];
  Object.assign(app.fileSelect, {
    index: 0, isOpen: true, selectShare: true, selectDir: true, previewRegex: false,
    activeView: 'plan', shareurl: 'https://pan.quark.cn/s/peppa',
    fileList: [{ fid: 'f1', file_name: 'E01.mp4', dir: false }],
    sourceFileList: [{ fid: 'f1', file_name: 'E01.mp4', dir: false }],
  });

  assert.equal(app.currentModalTaskCategory, '电视剧');
  const pending = app.onShareCategoryChange('儿童');
  assert.equal(app.formData.tasklist[0].savepath, '/NAS/儿童/小猪佩奇');
  assert.equal(app.formData.tasklist[0].addition.alist_sync.save_path, '/儿童/小猪佩奇');
  assert.equal(app.currentModalTaskCategory, '儿童');
  assert.equal(calls[0].url, '/regex_recommend');
  assert.equal(calls[1].url, '/preview_transfer_plan');
  assert.equal(calls[1].data.task.savepath, '/NAS/儿童/小猪佩奇');
  reply(calls[0], { key: '$TV_AUTO', label: '剧集智能重命名', preview: [] });
  reply(calls[1], { items: [], detected_languages: [], summary: { transfer_count: 0, skipped_count: 0, dir_skipped_count: 0, conflict_count: 0, has_conflicts: false, quark_dirs: [], nas_dirs: [] } });
  await flush();
  reply(calls[2], { preview: [], dir_preview: [], collision: false });
  await pending;

  // Switching to 电影 updates path without taskname subfolder and turns off organize_seasons
  const pendingMovie = app.onShareCategoryChange('电影');
  assert.equal(app.formData.tasklist[0].savepath, '/NAS/电影');
  assert.equal(app.formData.tasklist[0].addition.alist_sync.save_path, '/电影');
  assert.equal(app.formData.tasklist[0].pattern, '$MOVIE_AUTO');
  assert.equal(app.formData.tasklist[0].organize_seasons, false);
  reply(calls[3], { key: '$MOVIE_AUTO', label: '电影与字幕', preview: [] });
  reply(calls[4], { items: [], detected_languages: [], summary: { transfer_count: 0, skipped_count: 0, dir_skipped_count: 0, conflict_count: 0, has_conflicts: false, quark_dirs: [], nas_dirs: [] } });
  await flush();
  reply(calls[5], { preview: [], dir_preview: [], collision: false });
  await pendingMovie;
});

(async () => {
  for (const t of tests) {
    await t.fn();
  }
  console.log(`${tests.length} quick-flow UI tests passed`);
})().catch(err => {
  console.error(err);
  process.exit(1);
});
