// The extension's background: everything it is made of, one part per file.
//   background.js  reading along, out of brepper-recall (with typed.js); changed in a few marked lines
//   tabs.js        tabs and windows: find, open, wait, bring to the front, run something in a page
//   show.js        "show me the place" (its side in the page: show_page.js)
//   ops.js         the PC control in the page (page_tree.js, page_ops.js, page_rest.js)
//   reading.js     whether pages are read at all, and from which tabs
//   pair.js        the key somebody pasted, for an extension that was not loaded from Brepper's folder
//   bridge.js      the lines to Brepper, and what it may ask
//   notes.js       notes on pages, reading time, PDF files (in the page: note_page.js, dwell.js)
importScripts('background.js', 'tabs.js', 'show.js', 'ops.js', 'reading.js', 'pair.js', 'bridge.js', 'notes.js');
