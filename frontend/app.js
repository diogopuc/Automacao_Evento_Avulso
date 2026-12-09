const $ = (id) => document.getElementById(id);
const form = $('run-form');
const navigation = $('navigation');
const menuToggle = $('menu-toggle');
const menuLinks = [...navigation.querySelectorAll('a')];
const pages = [...document.querySelectorAll('[data-page]')];
const compactLayout = window.matchMedia('(max-width: 48rem)');
const states = {
  idle: 'Aguardando', running: 'Em execução', cancelling: 'Cancelando',
  cancelled: 'Cancelado', completed: 'Concluído', failed: 'Falha',
};
const reportKeys = ['letivas', 'detalhes'];
const mappingLabels = { matricula: 'Matrícula', data: 'Data', inicio: 'Início', fim: 'Fim' };
let available = {};
let ready = false;
let writing = false;
let busy = false;
let ignorePoll = 0;
let disconnected = false;
let pagePath;
let reportRevision = 0;
let reportStatus;

function setMenu(open) {
  navigation.hidden = !open;
  $('layout').classList.toggle('menu-collapsed', !open);
  menuToggle.setAttribute('aria-expanded', String(open));
  menuToggle.setAttribute('aria-label', open ? 'Fechar menu' : 'Abrir menu');
}

function navigate(path, focus = false) {
  const selected = menuLinks.find((link) => link.pathname === path) ?? menuLinks[0];
  pagePath = selected.pathname;
  for (const page of pages) page.hidden = page.dataset.page !== pagePath;
  for (const link of menuLinks) link.removeAttribute('aria-current');
  selected.setAttribute('aria-current', 'page');
  const heading = pages.find((page) => !page.hidden).querySelector('h1');
  document.title = `${heading.textContent} | Eventos Avulsos · PUCPR`;
  if (compactLayout.matches) setMenu(false);
  if (focus) {
    heading.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  if (pagePath === '/relatorios' && ready) loadReport();
  if (pagePath === '/pastas' && ready) loadFolders();
}

menuToggle.addEventListener('click', () => setMenu(navigation.hidden));
function goTo(path) {
  if (location.pathname !== path) history.pushState(null, '', path);
  navigate(path, true);
}

document.addEventListener('click', (event) => {
  const link = event.target.closest('a[href]');
  if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  if (link.origin !== location.origin || !menuLinks.some((item) => item.pathname === link.pathname) || link.hash) return;
  event.preventDefault();
  goTo(link.pathname);
});
navigation.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    setMenu(false);
    menuToggle.focus();
  }
});
compactLayout.addEventListener('change', ({ matches }) => setMenu(!matches));
window.addEventListener('popstate', () => navigate(location.pathname, true));
menuToggle.hidden = false;
setMenu(!compactLayout.matches);
navigate(location.pathname === '/' ? location.hash.replace('#', '/') : location.pathname);

async function request(path, payload) {
  const options = payload === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Não foi possível completar a solicitação.');
  return result;
}

function showError(message = '') {
  $('error').textContent = message;
  $('error').hidden = !message;
}

function syncForm() {
  const source = form.elements.source.value;
  const excel = source === 'excel';
  const sql = source === 'sql';
  const internal = source === 'letivas';
  const locked = !ready || busy || writing || disconnected;
  $('excel-fields').hidden = !excel;
  $('sql-hint').hidden = !sql;
  $('letivas-hint').hidden = !internal;
  $('source-options').disabled = locked;
  $('profile').disabled = locked;
  for (const id of ['excel-path', 'select-excel', 'start', 'end']) $(id).disabled = !excel || locked;
  $('run').disabled = locked;
  $('follow-run').hidden = !busy;
  $('validate').disabled = locked;
  $('validate').hidden = busy || internal;
  $('preview').disabled = locked;
  $('preview').hidden = busy;
  $('validate').textContent = sql ? 'Testar conexão e consultas' : 'Validar base';
}

function updateReports() {
  for (const key of reportKeys) $(`${key}-row`).hidden = busy || !available[key];
  $('reports-empty').hidden = !busy && reportKeys.some((key) => available[key]);
  $('reports-empty').cells[0].textContent = busy ? 'Os arquivos ficam disponíveis ao concluir a verificação.' : 'Nenhum relatório disponível nesta pasta.';
}

const filterFields = [
  ['filter-campus', ['Campus'], 'exact'],
  ['filter-docente', ['Docente', 'Nome do docente', 'Professor'], 'text'],
  ['filter-atividade', ['Atividade / Disciplina', 'Disciplina / Atividade', 'Atividade', 'Disciplina'], 'text'],
  ['filter-solicitante', ['Solicitante', 'Nome do solicitante', 'E-mail do solicitante'], 'text'],
  ['filter-resultado', ['Resultado da verificação'], 'status'],
  ['filter-intrajornada', ['Validação intrajornada'], 'status'],
  ['filter-interjornada', ['Validação interjornada'], 'status'],
];
const reportFilters = $('report-filters');
const reportViewport = $('report-preview');
const validationToggle = $('toggle-report-validation');
const validationFilters = $('report-validation-filters');
let filterColumns = [];
let reportRows = [];

function normalizeFilter(value) {
  return String(value ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, '').toLocaleLowerCase('pt-BR').trim();
}

function applyReportFilters() {
  const active = filterColumns.flatMap(({ control, index, mode }) => {
    const value = normalizeFilter(control.value);
    return index >= 0 && value ? [{ index, mode, value }] : [];
  });
  let visible = 0;
  for (const { row, values } of reportRows) {
    row.hidden = !active.every(({ index, mode, value }) => {
      const cell = values[index];
      if (mode === 'exact') return cell === value;
      if (mode === 'status') return cell === value || cell.startsWith(`${value} `) || cell.startsWith(`${value}:`);
      return cell.includes(value);
    });
    if (!row.hidden) visible += 1;
  }
  $('report-no-matches').hidden = visible > 0;
  const validationCount = active.filter(({ mode }) => mode === 'status').length;
  $('validation-filter-count').textContent = validationCount;
  $('validation-filter-count').hidden = validationCount === 0;
  validationToggle.setAttribute('aria-label', validationCount ? `Filtros de validação (${validationCount} ativos)` : 'Filtros de validação');
  $('clear-report-filters').hidden = active.length === 0;
  reportViewport.hidden = visible === 0;
  reportViewport.scrollTop = 0;
  $('report-count').textContent = active.length
    ? `${visible.toLocaleString('pt-BR')} de ${reportRows.length.toLocaleString('pt-BR')} solicitações`
    : reportRows.length === 1 ? '1 solicitação' : `${reportRows.length.toLocaleString('pt-BR')} solicitações`;
}

validationToggle.addEventListener('click', () => {
  validationFilters.hidden = !validationFilters.hidden;
  validationToggle.setAttribute('aria-expanded', String(!validationFilters.hidden));
});
reportFilters.addEventListener('input', applyReportFilters);
reportFilters.addEventListener('submit', (event) => event.preventDefault());
reportFilters.addEventListener('reset', () => requestAnimationFrame(applyReportFilters));

async function loadReport() {
  const revision = ++reportRevision;
  const message = $('report-message');
  $('report-view').hidden = true;
  message.hidden = false;
  if (busy || !available.letivas) {
    message.textContent = busy ? 'Aguarde o término da execução.' : 'Execute uma verificação para gerar o relatório.';
    return;
  }
  message.textContent = 'Carregando relatório…';
  try {
    const report = await request('/api/reports/letivas/preview');
    if (revision !== reportRevision) return;
    if (!report.total) {
      message.textContent = 'O relatório não contém solicitações letivas.';
      return;
    }
    const headers = report.columns.map((title) => normalizeFilter(title).replace(/\s*\/\s*/g, '/'));
    filterColumns = filterFields.map(([id, aliases, mode]) => {
      const index = aliases.map((alias) => headers.indexOf(normalizeFilter(alias).replace(/\s*\/\s*/g, '/')))
        .find((position) => position >= 0) ?? -1;
      const control = $(id);
      control.disabled = index < 0;
      control.title = index < 0 ? 'Coluna indisponível neste relatório' : '';
      return { control, index, mode };
    });
    const campus = $('filter-campus');
    const preferredCampus = campus.value;
    const campusIndex = filterColumns[0].index;
    const campuses = new Map();
    if (campusIndex >= 0) {
      for (const values of report.rows) {
        const name = String(values[campusIndex] ?? '').trim();
        if (name && !campuses.has(normalizeFilter(name))) campuses.set(normalizeFilter(name), name);
      }
    }
    campus.replaceChildren(new Option('Todos', ''), ...[...campuses]
      .sort(([, a], [, b]) => a.localeCompare(b, 'pt-BR'))
      .map(([value, name]) => new Option(name, value)));
    campus.value = campuses.has(preferredCampus) ? preferredCampus : '';
    const resultIndices = new Set(filterColumns.filter(({ mode }) => mode === 'status').map(({ index }) => index));
    const heading = document.createElement('tr');
    for (const title of report.columns) {
      const cell = document.createElement('th');
      cell.scope = 'col';
      cell.textContent = title;
      heading.append(cell);
    }
    const rows = document.createDocumentFragment();
    reportRows = [];
    for (const values of report.rows) {
      const row = document.createElement('tr');
      values.forEach((value, index) => {
        const cell = row.insertCell();
        cell.textContent = value ?? '';
        if (resultIndices.has(index)) {
          cell.classList.add('result-cell');
          if (/^(Conflito|Não conforme)/.test(String(value))) cell.classList.add('result-conflict');
        }
      });
      reportRows.push({ row, values: values.map(normalizeFilter) });
      rows.append(row);
    }
    $('preview-head').replaceChildren(heading);
    $('preview-body').replaceChildren(rows);
    $('report-view').hidden = false;
    reportViewport.scrollTo(0, 0);
    applyReportFilters();
    message.hidden = true;
  } catch (error) {
    if (revision === reportRevision) message.textContent = error.message;
  }
}

const folderLabels = {
  input: 'Entrada das solicitações', data: 'Bases e consultas', output: 'Resultados',
  versions: 'Versionamento', logs: 'Logs',
};

async function loadFolders() {
  const list = $('folder-list');
  const message = $('folder-message');
  try {
    const { folders } = await request('/api/config');
    const rows = Object.entries(folderLabels).map(([key, label]) => {
      const row = document.createElement('div');
      const name = document.createElement('dt');
      const info = document.createElement('dd');
      const path = document.createElement('span');
      name.textContent = label;
      path.textContent = folders[key].path;
      info.append(path);
      if (folders[key].exists) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = 'Abrir no Explorador';
        button.setAttribute('aria-label', `Abrir pasta ${label} no Explorador`);
        button.addEventListener('click', async () => {
          showError();
          try { await request('/api/open-folder', { folder: key }); }
          catch (error) { showError(error.message); }
        });
        info.append(button);
      } else {
        const hint = document.createElement('small');
        hint.textContent = 'Pasta ainda indisponível';
        info.append(hint);
      }
      row.append(name, info);
      return row;
    });
    list.replaceChildren(...rows);
    list.hidden = false;
    message.hidden = true;
  } catch (error) {
    message.textContent = error.message;
    message.hidden = false;
  }
}

function render(state) {
  busy = state.status === 'running' || state.status === 'cancelling';
  const warning = state.status === 'completed' && state.summary.status.toLowerCase().includes('pendências');
  $('badge').textContent = warning ? 'Concluído com pendências' : states[state.status];
  $('badge').dataset.state = warning ? 'warning' : state.status;
  $('percent').textContent = `${state.progress}%`;
  $('progress').value = state.progress;
  const stage = state.status === 'idle' ? 'Configure a fonte da agenda e execute a verificação.' : state.stage;
  if ($('stage').textContent !== stage) $('stage').textContent = stage;
  $('cancel').hidden = !busy;
  $('cancel').disabled = writing || state.status === 'cancelling' || state.progress >= 90;
  $('metrics').hidden = !state.summary;
  for (const cell of $('metrics').querySelectorAll('[data-key]')) {
    cell.textContent = state.summary?.[cell.dataset.key]?.toLocaleString('pt-BR') ?? '';
  }
  $('logs').hidden = !state.logs.length;
  $('logs-empty').hidden = Boolean(state.logs.length);
  $('view-results').hidden = state.status !== 'completed';
  const logs = state.logs.join('\n');
  if ($('logs').textContent !== logs) $('logs').textContent = logs;
  if (state.status === 'completed') available = { letivas: true, detalhes: true };
  updateReports();
  syncForm();
  if (pagePath === '/relatorios' && reportStatus !== state.status) loadReport();
  reportStatus = state.status;
}

async function act(path, options) {
  $('validation-result').hidden = true;
  $('mapping').hidden = true;
  writing = true;
  ignorePoll += 1;
  syncForm();
  showError();
  $('cancel').disabled = true;
  try {
    const state = await request(path, options);
    writing = false;
    render(state);
    if (path === '/api/run') goTo('/acompanhamento');
  } catch (error) {
    writing = false;
    syncForm();
    showError(error.message);
  }
}

form.addEventListener('change', () => {
  $('validation-result').hidden = true;
  $('mapping').hidden = true;
  syncForm();
});
form.addEventListener('submit', (event) => {
  event.preventDefault();
  if (!ready || writing || busy || disconnected) return;
  act('/api/run', Object.fromEntries(new FormData(form)));
});
$('cancel').addEventListener('click', () => act('/api/cancel', {}));
async function inspect(path, renderResult, pendingMessage = 'Conferindo arquivos…') {
  if (!ready || writing || busy || disconnected) return;
  const payload = Object.fromEntries(new FormData(form));
  writing = true;
  ignorePoll += 1;
  syncForm();
  showError();
  const result = $('validation-result');
  $('mapping').hidden = true;
  result.textContent = pendingMessage;
  result.hidden = false;
  try {
    renderResult(await request(path, payload));
  } catch (error) {
    result.hidden = true;
    showError(error.message);
  } finally {
    writing = false;
    syncForm();
  }
}

$('select-excel').addEventListener('click', async () => {
  await inspect('/api/select-excel', ({ excelPath }) => {
    if (excelPath) $('excel-path').value = excelPath;
    $('validation-result').hidden = true;
  }, 'Aguardando a seleção da planilha na janela do Explorador.');
  $('select-excel').focus();
});
$('validate').addEventListener('click', () => {
  if (!$('excel-path').reportValidity()) return;
  inspect('/api/validate-source', ({ message }) => { $('validation-result').textContent = message; });
});
$('preview').addEventListener('click', () => {
  inspect('/api/preview', ({ count, file, sheet, mapping, missing }) => {
    const fields = [];
    for (const [key, label] of Object.entries(mappingLabels)) {
      const name = document.createElement('dt');
      const value = document.createElement('dd');
      name.textContent = label;
      value.textContent = mapping[key] ?? 'Coluna não localizada';
      fields.push(name, value);
    }
    const folders = missing.length ? ` Pastas ausentes: ${missing.join(', ')}.` : '';
    $('mapping-file').textContent = `Arquivos encontrados: ${count}. Prévia de ${file}, aba ${sheet}.${folders}`;
    $('mapping-fields').replaceChildren(...fields);
    $('validation-result').hidden = true;
    $('mapping').hidden = false;
  });
});

async function poll() {
  const revision = ignorePoll;
  try {
    if (!ready) {
      const config = await request('/api/config');
      if (!config.profiles.length) throw new Error('Cadastre um perfil de template em config/config.json.');
      $('profile').replaceChildren(...config.profiles.map((profile) => new Option(profile.name, profile.id)));
      form.elements.source.value = ['sql', 'letivas'].includes(config.source) ? config.source : 'excel';
      $('excel-path').value = config.excelPath;
      available = config.reports;
      ready = true;
      if (pagePath === '/pastas') loadFolders();
      showError();
    }
    if (!writing) {
      const state = await request('/api/state');
      if (revision === ignorePoll) {
        if (disconnected) showError();
        disconnected = false;
        render(state);
      }
    }
  } catch (error) {
    if (revision === ignorePoll) {
      disconnected = true;
      syncForm();
      showError(`Servidor local indisponível. ${error.message}`);
    }
  } finally {
    setTimeout(poll, 1100);
  }
}

syncForm();
poll();
