const fs = require('fs');
const assert = require('assert');
const vm = require('vm');

const html = fs.readFileSync(process.env.QAS_INDEX_HTML || require("node:path").resolve(__dirname, "../overlay/app/templates/index.html"), 'utf8');
const start = html.indexOf('const QUICK_TASK_TEMPLATE');
const end = html.indexOf('var app = new Vue');

assert.notStrictEqual(start, -1, 'QUICK_TASK_TEMPLATE should be defined');
assert.notStrictEqual(end, -1, 'Vue app bootstrap should exist');
assert.ok(end > start, 'quick task template should be defined before Vue app bootstrap');

const quickTaskCode = html.slice(start, end);
const context = {};
vm.createContext(context);
vm.runInContext(`${quickTaskCode}\nthis.createQuickTaskFromTemplate = createQuickTaskFromTemplate;`, context);

assert.ok(!quickTaskCode.includes('/local'), 'quick task template should not contain /local');

function createTask(type, sync = true) {
  return JSON.parse(JSON.stringify(
    context.createQuickTaskFromTemplate('主角', 'https://pan.quark.cn/s/example', sync, type)
  ));
}

function assertBaseTask(task, type, sync) {
  assert.strictEqual(task.taskname, '主角');
  assert.strictEqual(task.shareurl, 'https://pan.quark.cn/s/example');
  assert.strictEqual(task.enddate, '2099-01-15');
  assert.deepStrictEqual(task.runweek, [1, 2, 3, 4, 5, 6, 7]);
  assert.strictEqual(task.ignore_extension, false);
  assert.strictEqual(task.update_subdir, '');
  assert.strictEqual(task.update_subdir_resave_mode, null);
  assert.strictEqual(task.addition.alist_sync.enable, sync);
  assert.strictEqual(task.addition.alist_sync.full_path_mode, false);
  assert.strictEqual(task.addition.alist_strm_gen.auto_gen, false, `${type} should not auto generate strm`);
}

['电视剧', '动漫', '儿童'].forEach((type) => {
  const task = createTask(type);
  assertBaseTask(task, type, true);
  assert.strictEqual(task.savepath, `/NAS/${type}/主角`);
  assert.strictEqual(task.pattern, '$TV_REGEX');
  assert.strictEqual(task.replace, '');
  assert.strictEqual(task.addition.alist_sync.save_path, `/${type}/主角`);
  assert.strictEqual(task.addition.alist_sync.verify_path, '');
});

const showTask = createTask('综艺');
assertBaseTask(showTask, '综艺', true);
assert.strictEqual(showTask.savepath, '/NAS/综艺/主角');
assert.strictEqual(showTask.pattern, '^(?!.*纯享)(?!.*加更)(?!.*抢先)(?!.*预告).*?第\\d+期.*');
assert.strictEqual(showTask.replace, '{II}.{TASKNAME}.{DATE}.第{E}期{PART}.{EXT}');
assert.strictEqual(showTask.addition.alist_sync.save_path, '/综艺/主角');
assert.strictEqual(showTask.addition.alist_sync.verify_path, '');

const movieTask = createTask('电影');
assertBaseTask(movieTask, '电影', true);
assert.strictEqual(movieTask.savepath, '/NAS/电影');
assert.strictEqual(movieTask.pattern, '(?i).*\\.(mp4|mkv|avi|mov|wmv|flv|webm|m4v|ts|m2ts|iso|ass|ssa|srt|sub|idx|vtt)$');
assert.strictEqual(movieTask.replace, '{TASKNAME}.{EXT}');
assert.strictEqual(movieTask.addition.alist_sync.save_path, '/电影');
assert.strictEqual(movieTask.addition.alist_sync.verify_path, '');

const disabledTask = createTask('电视剧', false);
assert.strictEqual(disabledTask.addition.alist_sync.enable, false);
assert.strictEqual(disabledTask.addition.alist_sync.save_path, '/电视剧/主角');
assert.strictEqual(disabledTask.addition.alist_sync.verify_path, '');

const enabledTask = createTask('电视剧', true);
enabledTask.addition.alist_sync.enable = false;
const freshTask = createTask('电视剧', true);
assert.strictEqual(freshTask.addition.alist_sync.enable, true, 'template clone should not be mutated by previous results');

// Smart defaults by media type
['电视剧', '动漫', '儿童'].forEach((type) => {
  const t = createTask(type);
  assert.strictEqual(t.exclude_extras, true, `${type} should exclude extras by default`);
  assert.strictEqual(t.organize_seasons, true, `${type} should organize seasons by default`);
  assert.strictEqual(t.recursive_rename, true, `${type} should recursive rename by default`);
  assert.strictEqual(t.lang_prefer, '', `${type} should default to any language`);
});
assert.strictEqual(showTask.exclude_extras, true);
assert.strictEqual(showTask.organize_seasons, false);
assert.strictEqual(showTask.recursive_rename, true);
assert.strictEqual(movieTask.exclude_extras, true);
assert.strictEqual(movieTask.organize_seasons, false);
assert.strictEqual(movieTask.recursive_rename, false);

const customLangTask = JSON.parse(JSON.stringify(
  context.createQuickTaskFromTemplate('名侦探柯南', 'https://pan.quark.cn/s/conan', true, '动漫', {
    lang_prefer: 'mandarin',
    exclude_extras: true,
    organize_seasons: false,
  })
));
assert.strictEqual(customLangTask.lang_prefer, 'mandarin');
assert.strictEqual(customLangTask.organize_seasons, false);
assert.strictEqual(customLangTask.recursive_rename, true);

