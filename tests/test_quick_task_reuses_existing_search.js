const fs = require('fs');
const assert = require('assert');

const html = fs.readFileSync(process.env.QAS_INDEX_HTML || require("node:path").resolve(__dirname, "../overlay/app/templates/index.html"), 'utf8');

assert.ok(
  html.includes('v-if="smart_param.showSuggestions && smart_param.taskSuggestions.success && smart_param.index === \'quickTask\'"'),
  'quick task modal should render the same smart_param search result object used by normal add task'
);
assert.ok(
  html.includes('v-for="(suggestion, sIndex) in smart_param.taskSuggestions.data"'),
  'quick task modal should iterate over smart_param.taskSuggestions.data'
);
assert.ok(
  html.includes("this.searchSuggestions('quickTask', this.quickTask.name, deep);"),
  'quick task search should delegate to the existing searchSuggestions method'
);
assert.ok(
  html.includes("v-if=\"smart_param.isSearching && smart_param.index === 'quickTask'\""),
  'quick task search spinner should use the existing smart_param loading state'
);
assert.ok(
  !html.includes('verifyQuickTaskLinks'),
  'quick task search should not have a separate verification implementation'
);
assert.ok(
  !html.includes('quickTask.suggestions'),
  'quick task search should not keep a separate suggestions object'
);
