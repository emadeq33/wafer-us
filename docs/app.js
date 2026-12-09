'use strict';
// Wafer US: the city is picked once and kept in this browser; only that city's file is loaded,
// so stores without a branch there never show up.
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const CATS = [['all', 'All'], ['produce', 'Produce'], ['dairy', 'Dairy & Eggs'], ['meat', 'Meat & Seafood'], ['pantry', 'Pantry'],
  ['beverages', 'Beverages'], ['snacks', 'Snacks'], ['household', 'Household'], ['personal', 'Personal Care']];
const TAXED = new Set(['household', 'personal']);
let cities = [], stores = {}, offers = [], brands = {}, cat = 'all', city = null;
// Preferred brands per category: {cat: [brand, ...]}; an empty or missing list means every brand.
let prefs = JSON.parse(localStorage.getItem('wafer-us-brands') || '{}');

const withTax = o => $('tax').checked && TAXED.has(o.cat) ? o.price * (1 + city.tax / 100) : o.price;
const money = (o, n) => '$' + n.toFixed(2) + (o.per ? '/lb' : '');
const storeName = o => stores[o.store] ? stores[o.store].name : o.store;
const adLink = o => stores[o.store] ? stores[o.store].ad : '#';
const isDelivery = o => stores[o.store] && stores[o.store].type === 'delivery';
const storeLabel = o => '<a href="' + esc(adLink(o)) + '" target="_blank" rel="noopener">' + esc(storeName(o)) + '</a>' +
  (isDelivery(o) ? ' <span class="fast">Rapid Delivery</span>' : '');
const brandOk = o => !(prefs[o.cat] && prefs[o.cat].length) || prefs[o.cat].includes(o.brand);

function render() {
  const q = $('q').value.trim().toLowerCase();
  const delivery = $('fast').checked;
  const groups = new Map();
  for (const o of offers) {
    if (cat !== 'all' && o.cat !== cat) continue;
    if (!delivery && isDelivery(o)) continue;
    if (!brandOk(o)) continue; // hidden brands never compete for Lowest Price
    if (q && !q.split(/\s+/).every(w => o.key.includes(w))) continue;
    const g = o.g || o.key;
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(o);
  }
  // One row per store in each card: that store's cheapest match.
  const list = [...groups.values()].map(g => {
    const seen = new Set();
    return g.sort((a, b) => a.price - b.price).filter(o => !seen.has(o.store) && seen.add(o.store));
  });
  if (q) list.sort((a, b) => a[0].price - b[0].price);
  $('list').innerHTML = list.map(g => {
    const best = g[0];
    return '<article class="card">' + (best.img ? '<img class="pic" src="' + esc(best.img) + '" alt="" loading="lazy">' : '') +
      '<h3>' + esc(best.name) + '</h3>' + '<div class="muted note">' + esc([best.brand, best.size].filter(Boolean).join(' · ')) + '</div>' +
      '<div class="best"><b>' + money(best, withTax(best)) + '</b>' + (best.was ? '<span class="was">$' + best.was.toFixed(2) + '</span>' : '') +
      '<span class="tag">Lowest Price: ' + esc(storeName(best)) + '</span>' + (isDelivery(best) ? '<span class="fast">Rapid Delivery</span>' : '') +
      (best.is_promo === true ? '<span class="deal">Weekly Deal</span>' : '') + '</div>' +
      '<div class="muted note">' + (best.deal ? esc(best.deal) + ' · ' : '') + (best.until ? 'through ' + esc(best.until) + ' · ' : '') +
      '<a href="' + esc(adLink(best)) + '" target="_blank" rel="noopener">' + (best.is_promo === true ? 'weekly ad' : 'store') + '</a></div>' +
      (g.length > 1 ? '<ul>' + g.map(o => '<li><span>' + storeLabel(o) + '</span><span>' + (o.is_promo === true ? '<span class="deal">Weekly Deal</span> ' : '') +
        money(o, withTax(o)) + '</span></li>').join('') + '</ul>' : '') +
      '</article>';
  }).join('');
  $('info').textContent = list.length ? list.length + ' products' : (offers.length ? 'No results.' : 'No offers for your city yet today.');
  const n = Object.values(prefs).reduce((s, l) => s + l.length, 0);
  $('brandsBtn').textContent = 'Preferred Brands' + (n ? ' (' + n + ')' : '');
}

function drawCats() {
  $('cats').innerHTML = CATS.map(c => '<button type="button" data-c="' + c[0] + '" class="' + (c[0] === cat ? 'on' : '') + '" aria-pressed="' + (c[0] === cat) + '">' + esc(c[1]) + '</button>').join('');
}

function drawBrands() {
  const f = $('bq').value.trim().toLowerCase();
  $('blist').innerHTML = CATS.slice(1).filter(c => brands[c[0]]).map(c => {
    const mine = prefs[c[0]] || [];
    const shown = brands[c[0]].filter(b => !f || b.toLowerCase().includes(f) || mine.includes(b));
    if (!shown.length) return '';
    return '<details' + (f || c[0] === cat || mine.length ? ' open' : '') + '><summary>' + esc(c[1]) +
      (mine.length ? ' (' + mine.length + ' selected)' : ' (all brands)') + '</summary><div class="blist">' +
      shown.map(b => '<label><input type="checkbox" data-cat="' + c[0] + '" value="' + esc(b) + '"' + (mine.includes(b) ? ' checked' : '') + '> ' + esc(b) + '</label>').join('') +
      '</div>' + (mine.length ? '<button type="button" data-clear="' + c[0] + '">Show all brands</button>' : '') + '</details>';
  }).join('');
}

function savePrefs() {
  localStorage.setItem('wafer-us-brands', JSON.stringify(prefs));
  render();
}

async function loadCity(id) {
  city = cities.find(x => x.id === id);
  if (!city) return $('dlg').showModal();
  localStorage.setItem('wafer-us-city', id);
  $('where').textContent = '📍 ' + city.name;
  try {
    const r = await fetch('offers/' + id + '.json', { cache: 'no-cache' });
    offers = r.ok ? (await r.json()).offers : [];
  } catch (e) { offers = []; }
  const have = new Set(offers.map(o => o.store));
  const missing = Object.values(stores).filter(s => (s.cities === 'all' || s.cities.split(' ').includes(id)) && !have.has(s.id));
  $('nodata').textContent = missing.length ? 'No prices available yet for: ' + missing.map(s => s.name).join(', ') + '.' : '';
  render();
}

async function start() {
  [cities, stores, brands] = await Promise.all([fetch('cities.json').then(r => r.json()), fetch('stores.json').then(r => r.json()),
    fetch('brands.json').then(r => r.ok ? r.json() : {}).catch(() => ({}))]);
  stores = Object.fromEntries(stores.map(s => [s.id, s]));
  $('cities').innerHTML = cities.map(c => '<button type="button" data-city="' + c.id + '">' + esc(c.name) + '</button>').join('');
  $('tax').checked = localStorage.getItem('wafer-us-tax') === '1';
  $('fast').checked = localStorage.getItem('wafer-us-delivery') === '1';
  drawCats();
  loadCity(localStorage.getItem('wafer-us-city'));
}

$('cities').onclick = e => { const b = e.target.closest('[data-city]'); if (b) { $('dlg').close(); loadCity(b.dataset.city); } };
$('cats').onclick = e => { const b = e.target.closest('[data-c]'); if (b) { cat = b.dataset.c; drawCats(); render(); } };
$('pick').onclick = () => $('dlg').showModal();
$('q').oninput = render;
$('tax').onchange = () => { localStorage.setItem('wafer-us-tax', $('tax').checked ? '1' : '0'); render(); };
$('fast').onchange = () => { localStorage.setItem('wafer-us-delivery', $('fast').checked ? '1' : '0'); render(); };
$('brandsBtn').onclick = () => { $('bq').value = ''; drawBrands(); $('bdlg').showModal(); };
$('bq').oninput = drawBrands;
$('bdone').onclick = () => $('bdlg').close();
$('blist').onchange = e => {
  const i = e.target;
  if (!i.dataset.cat) return;
  const l = new Set(prefs[i.dataset.cat] || []);
  i.checked ? l.add(i.value) : l.delete(i.value);
  prefs[i.dataset.cat] = [...l];
  savePrefs();
};
$('blist').onclick = e => {
  const b = e.target.closest('[data-clear]');
  if (b) { delete prefs[b.dataset.clear]; savePrefs(); drawBrands(); }
};
start();
