// The hands of "Do it" in a page: lines of lists that open with a click, sliders, marking words, where something is
// dropped, and whom a message would reach. The pages stand in pages/ (the same ones a person can open and try).
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { here, sleep, until } from './lib.mjs';

export async function run({ b, br, w, check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('hands: ' + name, ok, say); };
  const tree = async () => JSON.parse((await b.call('tree')).tree);
  const at = (t, name, kind) => t.controls.find((c) => c.name.includes(name) && (!kind || c.kind === kind));
  const open = async (file) => {
    const [name, q] = file.split('?');
    w.routes['/' + name] = readFileSync(join(here, 'pages', name + '.html'), 'utf8');
    const o = await b.call('open', { url: w.base + '/' + file });
    return br.ctx.pages().find((x) => x.url() === o.url && (!q || x.url().endsWith(q)));
  };
  const click = (c) => b.ask('click', { number: c.id, name: c.name });
  const type = (c, text) => b.ask('type', { number: c.id, name: c.name, text });
  const brief = (t) => t.controls.map((c) => `${c.kind}:${c.name}${c.in ? ' in ' + c.in : ''}`).join(' | ').slice(0, 900);

  // ---- lines of a list
  let p = await open('mail'), t = await tree(), r;
  const lines = t.controls.filter((c) => c.kind === 'row');
  is('the lines of a mail list are listed, each once', lines.length === 6 && lines[0].name.startsWith('Stadtwerke Münster · Rechnung – '), brief(t));
  is('their names are short', lines.every((c) => c.name.length <= 125));
  r = await click(at(t, 'Autohaus Krüger', 'row'));
  is('a click on a line opens that mail and nothing else', r.changed && (await p.evaluate(() => JSON.stringify([opened, ticked, starred]))) === '[["Autohaus Krüger"],[],[]]', JSON.stringify(r));
  p = await open('orders'); t = await tree();
  const flur = t.controls.filter((c) => c.name === 'Flur streichen');
  is('a link tells whose line it is in', flur.length === 2 && flur[0].in.startsWith('Malerbetrieb Sänger') && flur[1].in.startsWith('Elektro Funk') && at(t, 'Hecke schneiden').in === 'Gärtnerei Moos', brief(t));
  is('a line with a link of its own is not told twice', !t.controls.some((c) => c.kind === 'row' && c.name.includes('Dachrinne')));
  const card = at(t, 'Tischlerei Baum', 'row');
  r = card ? await click(card) : {};
  is('a line is clicked beside its own button', card && (await p.evaluate(() => JSON.stringify([opened, gone]))) === '[["Tischlerei Baum"],[]]', JSON.stringify(r));
  is('a large button that stands alone is no line', at(t, 'Alle Angebote ansehen')?.kind === 'clickable', JSON.stringify(at(t, 'Alle Angebote ansehen')));

  // ---- whom a message would reach
  p = await open('chat'); t = await tree();
  const field = () => at(t, 'Nachricht', 'textbox'), whom = (c) => b.ask('whom', { number: c ? c.id : 0 });
  r = await whom(field());
  is('the heading over the messages', /Jonas Weber/.test(r.head?.[0] || '') && !/Petra/.test(r.head?.[0] || ''), JSON.stringify(r));
  await click(at(t, 'Familie Klein')); t = await tree(); r = await whom(at(t, 'Senden'));
  is('the heading, not who wrote last, asked by the button', /^●? ?·? ?Familie Klein/.test(r.head?.[0] || ''), JSON.stringify(r));
  p = await open('chat?mark'); t = await tree(); await click(at(t, 'Petra Klein')); t = await tree(); r = await whom(field());
  is('a list that only marks: the heading still tells the truth', /Jonas Weber/.test(r.head?.[0] || '') && /Petra Klein/.test(r.rows?.[0] || ''), JSON.stringify(r));
  p = await open('compose'); t = await tree(); r = await whom(at(t, 'Senden'));
  is('the name beside the field "To"', r.to?.[0] === 'Jonas Weber', JSON.stringify(r));
  is('the page says it too', at(t, 'An').state.join() === 'beside it: "Jonas Weber"', brief(t));

  // ---- sliders
  p = await open('sliders'); t = await tree();
  const S = () => p.evaluate(() => window.S);
  is('a slider says where it stands and how far it goes', at(t, 'Preis bis').state.join() === 'holds "500",0 to 2000' && at(t, 'Kontrast').state.join().startsWith('holds "50",0 to 100'), brief(t) + JSON.stringify(at(t, 'Kontrast')));
  r = await type(at(t, 'Helligkeit'), '75'); is('the browser\'s own slider', (await S()).r === 75 && r.holds === '75', JSON.stringify(r));
  r = await type(at(t, 'Preis bis'), '1180'); is('one that stops at every fiftieth', [1150, 1200].includes((await S()).p) && r.holds === String((await S()).p), JSON.stringify(r));
  r = await type(at(t, 'Preis bis'), '3000'); is('not past its end', /2000/.test(r.error || '') && [1150, 1200].includes((await S()).p), JSON.stringify(r));
  r = await type(at(t, 'Kontrast'), '82'); is('one that takes the arrow keys', (await S()).k === 82 && r.holds === '82', JSON.stringify(r));
  r = await type(at(t, 'Lautheit'), '80 %'); is('one that only hears the mouse', (await S()).m === 8, JSON.stringify(r));
  r = await type(at(t, 'Wärme'), '60'); is('one that does not move is no success', /20/.test(r.error || ''), JSON.stringify(r));

  // ---- where something is dropped
  p = await open('board'); t = await tree();
  const drag = async (what, words) => {
    t = await tree();
    const c = at(t, what), from = c ? { x: c.x, y: c.y } : await p.evaluate((x) => { const q = [...document.querySelectorAll('.card')].find((e) => e.textContent === x).getBoundingClientRect(); return { x: q.x + q.width / 2, y: q.y + q.height / 2 }; }, what);
    const to = await b.ask('drop', { words, number: c ? c.id : 0 });
    if (to.error || to.there || to.x === undefined) return to;
    await p.mouse.move(from.x, from.y); await p.mouse.down(); await p.mouse.move((from.x + to.x) / 2, (from.y + to.y) / 2, { steps: 5 }); await p.mouse.move(to.x, to.y, { steps: 5 }); await p.mouse.up();
    return to;
  };
  r = await drag('Strom abmelden', 'Fertig'); is('into an empty column by its heading', (await S()).h5.Fertig?.[0] === 'Strom abmelden', JSON.stringify(r) + JSON.stringify(await S()));
  r = await drag('Kisten packen', 'In Arbeit'); is('into a column with cards', (await S()).h5['In Arbeit']?.length === 2, JSON.stringify(r));
  r = await drag('Rasen mähen', 'Erledigt'); is('a board moved by the pointer', (await S()).pt.Erledigt?.length === 2, JSON.stringify(r));
  r = await b.ask('drop', { words: 'Müll', number: 0 }); is('no such place', /Müll/.test(r.error || ''), JSON.stringify(r));

  // ---- marking words
  p = await open('editor'); t = await tree();
  const ed = at(t, 'Rundbrief', 'textbox'), mark = (text, c) => b.ask('mark', { number: c ? c.id : 0, name: c ? c.name : '', text });
  const press = async (name) => { t = await tree(); return click(at(t, name, 'button')); };
  r = await mark('Dienstag', ed); await press('Fett'); is('a word is marked and made bold', (await S()).bold?.join() === 'Dienstag' && /1 of 2/.test(r.how || ''), JSON.stringify(r) + JSON.stringify(await S()));
  r = await b.ask('marked'); is('how the marked words look', /^bold$/.test(r.look || ''), JSON.stringify(r));
  r = await mark('in der Aula'); await press('Kursiv'); is('a passage over a link', (await S()).italic?.join('').includes('in der') && (await S()).italic?.join('').includes('Aula'), JSON.stringify(r) + JSON.stringify(await S()));
  await mark('Dienstag', at(await tree(), 'Rundbrief', 'textbox')); r = await mark('Dienstag'); is('the same words again: the next place', /2 of 2/.test(r.how || ''), JSON.stringify(r));
  t = await tree(); r = await mark('Brot', at(t, 'Notiz', 'field')); await press('Hervorheben'); is('a whole word in a plain field, not the start of a longer one', (await p.inputValue('#md')) === 'Milch, **Brot** und Brotaufstrich kaufen', JSON.stringify(r) + await p.inputValue('#md'));
  r = await mark('schließt um 18 Uhr'); is('words that can only be read', (await p.evaluate(() => String(getSelection()))) === 'schließt um 18 Uhr', JSON.stringify(r));
  r = await mark('Donnerstag', at(await tree(), 'Rundbrief', 'textbox')); is('words that are not there', /Donnerstag/.test(r.error || ''), JSON.stringify(r));

  r = await mark('Dienstag Ruth', at(await tree(), 'Rundbrief', 'textbox')); is('words that do not stand together', /in one piece/.test(r.error || ''), JSON.stringify(r));

  // ---- how the words of an editor look, and what is there to choose a look from
  p = await open('letter'); await sleep(200);
  const box = async () => (await tree(), at(t = await tree(), 'Brief', 'textbox')), looks = async () => (await box()).state.find((x) => x.startsWith('its words look')) || '';
  is('a text that is cut says so', (await box()).state.includes('holds "Hallo Oliver, Neue Version von Brepper F…"'), JSON.stringify((await box()).state));
  is('plain words: nothing is told', (await looks()) === '');
  r = await mark('Fragen beantworten Termine eintragen Texte vorlesen', await box()); is('a passage over several lines is marked', /^marked/.test(r.how || '') && /Fragen beantworten\s+Termine eintragen\s+Texte vorlesen/.test(await p.evaluate(() => String(getSelection()))), JSON.stringify(r));
  await p.evaluate(() => document.execCommand('insertUnorderedList')); is('a list is told', /bullet list: "Fragen beantworten" \/ "Termine eintragen" \/ "Texte"/.test(await looks()), await looks());
  await mark('Neue Version von Brepper', await box()); await click(at(t = await tree(), 'Fett', 'button')); is('bold letters are told', /bold: "Neue Version von Brepper"/.test(await looks()), await looks());
  is('a button that is on is told as pressed', at(t = await tree(), 'Fett', 'button').state.includes('pressed'));
  await p.evaluate(() => { document.execCommand('styleWithCSS', false, true); document.execCommand('foreColor', false, '#cc0000'); document.execCommand('fontSize', false, 5); }); is('a colour and the size are told', /bold, larger, red: "Neue Version von Brepper"/.test(await looks()), await looks());
  const cells = (await tree()).controls?.filter((c) => c.kind === 'gridcell') || []; is('colours to choose from', cells.map((c) => c.state.join()).join('|') === 'colour red|colour blue' && cells[0].name === 'RGB (255, 0, 0)', JSON.stringify(cells.map((c) => [c.name, c.state])));

  // ---- changing words of a text, and nothing else of it
  p = await open('editor?2'); t = await tree();
  const change = (old, neu, c, every) => b.ask('change', { number: c ? c.id : 0, name: c ? c.name : '', old, new: neu, every });
  const note = () => p.inputValue('#md'), letter = () => p.evaluate(() => document.getElementById('ed').innerText.replace(/\u00a0/g, ' '));
  r = await change('und Brotaufstrich', '', at(t, 'Notiz', 'field')); is('words are taken out of a field, with the gap', (await note()) === 'Milch, Brot kaufen', JSON.stringify(r) + await note());
  r = await change('Milch', 'Käse', at(await tree(), 'Notiz', 'field')); is('words are changed in a field', (await note()) === 'Käse, Brot kaufen' && /changed/.test(r.how || ''), JSON.stringify(r) + await note());
  await p.evaluate(() => { document.getElementById('md').value = 'Einkauf: Milch Brot und Eier'; });
  r = await change('und Eier', 'und', at(await tree(), 'Notiz', 'field')); is('words named on both sides only say where: no "und" is left', (await note()) === 'Einkauf: Milch Brot', JSON.stringify(r) + await note());
  r = await change('Dienstag', 'Mittwoch', at(await tree(), 'Rundbrief', 'textbox')); is('two places: which one is asked for', /2 times/.test(r.error || '') && !/Mittwoch/.test(await letter()), JSON.stringify(r));
  r = await change('Wer am Dienstag', 'Wer am Mittwoch', at(await tree(), 'Rundbrief', 'textbox')); is('words are changed in an editor', /am Dienstag um 19 Uhr in der Aula\.\s+Wer am Mittwoch nicht kann/.test(await letter()), JSON.stringify(r) + await letter());
  r = await change('Karl', ''); is('taken out of an editor, the formats stay', /bei Ruth\.$/.test((await letter()).trim()) && (await p.evaluate(() => document.querySelector('#ed i')?.textContent)) === 'Ruth', JSON.stringify(r) + await letter());
  await p.evaluate(() => { const m = document.getElementById('md'); m.value = 'Milch und Eier'; m.addEventListener('input', () => { if (!/Eier/.test(m.value)) m.value += ' Eier'; }); });
  r = await change('und Eier', '', at(await tree(), 'Notiz', 'field')); is('what the page takes in another way is taken back', (await note()) === 'Milch und Eier' && /taken back/.test(r.error || ''), JSON.stringify(r) + await note());
  await p.evaluate(() => { const d = document.createElement('input'); d.type = 'date'; d.value = '2026-12-30'; d.setAttribute('aria-label', 'Datum'); document.body.prepend(d); d.id = 'when'; });
  t = await tree(); r = await change('2026-12-30', '2026-12-31', (t.controls || t.items || []).find?.((c) => c.name === 'Datum') || at(t, 'Datum', 'field')); is('a date, where nothing can be marked, is written anew', (await p.inputValue('#when')) === '2026-12-31' && /changed/.test(r.how || ''), JSON.stringify(r));
  r = await b.ask('holds', { number: at(await tree(), 'Notiz', 'field').id, name: 'Notiz' }); is('all a field holds', r.text === 'Milch und Eier', JSON.stringify(r));
  await until(() => true, 10);
}
