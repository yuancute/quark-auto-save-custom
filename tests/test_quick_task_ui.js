const fs = require('fs');
const assert = require('assert');

const html = fs.readFileSync(process.env.QAS_INDEX_HTML || require("node:path").resolve(__dirname, "../overlay/app/templates/index.html"), 'utf8');

[
  'id="quickTaskModal"',
  '@click="openQuickTaskModal()"',
  'v-model="quickTask.name"',
  'v-model="quickTask.type"',
  'v-model="quickTask.shareurl"',
  'v-model="quickTask.sync"',
  '@click="searchQuickTaskSuggestions()"',
  '@click.prevent="selectQuickTaskSuggestion(suggestion)"',
  'createQuickTaskAndSelectShare',
  'fileSelect.fromQuickTask',
].forEach((marker) => {
  assert.ok(html.includes(marker), `missing UI marker: ${marker}`);
});

['电影', '电视剧', '综艺', '动漫', '儿童'].forEach((type) => {
  assert.ok(html.includes(`<option value="${type}">${type}</option>`), `missing quick task type option: ${type}`);
});

assert.ok(
  html.includes('type: "电视剧"'),
  'quick task type should default to 电视剧'
);

assert.ok(
  html.indexOf('id="quickTaskModal"') < html.indexOf('id="fileSelectModal"'),
  'quick task modal should be declared before the shared file select modal'
);
