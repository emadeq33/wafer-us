'use strict';
// Wafer US: the city is picked once and kept in this browser; only that city's file is loaded,
// so stores without a branch there never show up.
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const CATS = [['all', 'All'], ['produce', 'Produce'], ['dairy', 'Dairy & Eggs'], ['meat', 'Meat & Seafood'], ['pantry', 'Pantry'],
  ['beverages', 'Beverages'], ['snacks', 'Snacks'], ['household', 'Household'], ['personal', 'Personal Care']];
const TAXED = new Set(['household', 'personal']);
let cities = [], stores = {}, offers = [], cat = 'all', city = null;

const withTax = o => $('tax').checked && TAXED.has(o.cat) ? o.price * (1 + city.tax / 100) : o.price;
const money = (o, n) => '$' + n.toFixed(2) + (o.per ? '/lb' : '');
const storeName = o => stores[o.store] ? stores[o.store].name : o.store;
const adLink = o => stores[o.store] ? stores[o.store].ad : '#';

function render() {
  const q = $('q').value.trim().toLowerCase();
  const groups = new Map();
  for (const o of offers) {
    if (cat !== 'all' && o.cat !== cat) continue;
    if (q && !q.split(/\s+/).every(w => o.key.includes(w))) continue;
    if (!groups.has(o.key)) groups.set(o.key, []);
    groups.get(o.key).push(o);
  }
  const list = [...groups.values()].map(g => g.sort((a, b) => a.price - b.price));
  if (q) list.sort((a, b) => a[0].price - b[0].price);
  $('list').innerHTML = list.map(g => {
    const best = g[0];
    return '<article class="card">' + (best.img ? '<img class="pic" src="' + esc(best.img) + '" alt="" loading="lazy">' : '') +
      '<h3>' + esc(best.name) + '</h3>' + (best.size ? '<div class="muted note">' + esc(best.size) + '</div>' : '') +
      '<div class="best"><b>' + money(best, withTax(best)) + '</b>' + (best.was ? '<span class="was">$' + best.was.toFixed(2) + '</span>' : '') +
      '<span class="tag">Lowest Price: ' + esc(storeName(best)) + '</span>' + (best.is_promo === true ? '<span class="deal">Weekly Deal</span>' : '') + '</div>' +
      '<div class="muted note">' + (best.deal ? esc(best.deal) + ' · ' : '') + (best.until ? 'through ' + esc(best.until) + ' · ' : '') +
      '<a href="' + esc(adLink(best)) + '" target="_blank" rel="noopener">' + (best.is_promo === true ? 'weekly ad' : 'store') + '</a></div>' +
      (g.length > 1 ? '<ul>' + g.map(o => '<li><a href="' + esc(adLink(o)) + '" target="_blank" rel="noopener">' + esc(storeName(o)) + '</a><span>' + (o.is_promo === true ? '<span class="deal">Weekly Deal</span> ' : '') + money(o, withTax(o)) + '</span></li>').join('') + '</ul>' : '') +
      '</article>';
  }).join('');
  $('info').textContent = list.length ? list.length + ' products' : (offers.length ? 'No results.' : 'No offers for your city yet today.');
}

function drawCats() {
  $('cats').innerHTML = CATS.map(c => '<button type="button" data-c="' + c[0] + '" class="' + (c[0] === cat ? 'on' : '') + '" aria-pressed="' + (c[0] === cat) + '">' + esc(c[1]) + '</button>').join('');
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
  [cities, stores] = await Promise.all([fetch('cities.json').then(r => r.json()), fetch('stores.json').then(r => r.json())]);
  stores = Object.fromEntries(stores.map(s => [s.id, s]));
  $('cities').innerHTML = cities.map(c => '<button type="button" data-city="' + c.id + '">' + esc(c.name) + '</button>').join('');
  $('tax').checked = localStorage.getItem('wafer-us-tax') === '1';
  drawCats();
  loadCity(localStorage.getItem('wafer-us-city'));
}

$('cities').onclick = e => { const b = e.target.closest('[data-city]'); if (b) { $('dlg').close(); loadCity(b.dataset.city); } };
$('cats').onclick = e => { const b = e.target.closest('[data-c]'); if (b) { cat = b.dataset.c; drawCats(); render(); } };
$('pick').onclick = () => $('dlg').showModal();
$('q').oninput = render;
$('tax').onchange = () => { localStorage.setItem('wafer-us-tax', $('tax').checked ? '1' : '0'); render(); };
start();
