const databaseErrorKeys = {
  unavailable: 'launcher.database.error.unavailable',
  permissions: 'launcher.database.error.permissions',
  authentication: 'launcher.database.error.authentication',
  database_missing: 'launcher.database.error.database_missing',
  authentication_plugin: 'launcher.database.error.authentication_plugin',
  tls: 'launcher.database.error.tls',
  tls_required: 'launcher.database.error.tls_required',
  authentication_or_tls: 'launcher.database.error.authentication_or_tls',
  client_tools: 'launcher.database.error.client_tools',
};

function databasePayload() {
  return {
    mode: $('databaseMode').value,
    external_credential_id: $('databaseProfile').value || undefined,
    credential: {
      host: $('credentialHost').value.trim(), port: Number($('credentialPort').value),
      database: $('credentialDatabase').value.trim(), username: $('credentialUsername').value.trim(),
      password: $('credentialPassword').value,
    },
  };
}

function databaseModeChanged() {
  const external = $('databaseMode').value === 'external';
  $('externalDatabaseFields').hidden = !external;
  $('externalDatabaseFields').disabled = !external;
  for (const id of ['credentialHost', 'credentialPort', 'credentialDatabase', 'credentialUsername']) $(id).required = external;
  $('credentialPassword').required = external && !$('databaseProfile').value;
}

function databaseProfileChanged() {
  const row = state.credentials.find(item => item.id === $('databaseProfile').value) || {};
  $('credentialHost').value = row.host || '';
  $('credentialPort').value = row.port || 3306;
  $('credentialDatabase').value = row.database || '';
  $('credentialUsername').value = row.username || 'root';
  $('credentialPassword').value = '';
  databaseModeChanged();
}

async function loadDatabaseManagement() {
  clearManagedCredentials();
  try {
    const [current, profiles] = await Promise.all([api('/api/launcher/database'), api('/api/launcher/credentials')]);
    state.database = current;
    state.credentials = profiles.credentials;
    const binding = current.binding;
    $('databaseCurrent').textContent = current.error || (current.configuration_required ? SdI18n.t('launcher.database.configurationRequired') : current.legacy ? SdI18n.t('launcher.database.legacy') :
      binding?.mode === 'managed' ? SdI18n.t('launcher.database.managed') : SdI18n.t('launcher.database.external'));
    $('databaseTargets').replaceChildren();
    for (const [name, row] of Object.entries(current.targets)) {
      const line = document.createElement('p');
      line.textContent = `${name}: ${row.error || (row.target ? `${row.target.username}@${row.target.host}:${row.target.port}/${row.target.name}` : SdI18n.t('launcher.database.local'))}`;
      if (row.connected === false) line.textContent += ' · ' + SdI18n.t('launcher.database.error.unavailable');
      if (row.state === 'stopped' || row.state === 'failed') line.textContent += ' · ' + SdI18n.t('launcher.database.stopped');
      $('databaseTargets').append(line);
    }
    renderDatabaseOutboxes(current.outboxes || []);
    $('databaseMode').value = binding?.mode || (current.managed_installed ? 'managed' : 'external');
    const profile = $('databaseProfile');
    profile.replaceChildren(new Option(SdI18n.t('launcher.database.newProfile'), ''));
    for (const row of state.credentials) profile.append(new Option(row.name, row.id));
    profile.value = binding?.external_credential_id || '';
    databaseProfileChanged();
    const admin = state.status?.services.find(item => item.name === 'db_admin');
    $('databaseAdminLink').href = `${window.location.protocol}//${window.location.hostname}:${admin?.port || 8093}/admin`;
    if (current.last_result) showDatabaseResult(current.last_result);
    await revealManagedCredentials();
  } catch (error) {
    $('databaseResult').textContent = error.message;
  }
}

function showDatabaseResult(result) {
  const lines = [result.ok ? SdI18n.t(result.stage === 'complete' ? 'launcher.database.applied' : 'launcher.database.tested') : SdI18n.t('launcher.database.failed')];
  if (result.error) lines.push(result.error);
  for (const [name, row] of Object.entries(result.services || {})) {
    const details = row.error ? SdI18n.t(databaseErrorKeys[row.error] || 'launcher.database.failed') : row.version || row.state || '';
    const missing = row.missing?.length ? SdI18n.t('launcher.database.missing', {value: row.missing.join(', ')}) : '';
    lines.push(`${name}: ${details} ${missing}`);
    if (row.tools) lines.push(...Object.values(row.tools));
  }
  if (!result.stage) lines.push(SdI18n.t('launcher.database.grantsHint'));
  if (result.archives?.length) lines.push(SdI18n.t('launcher.database.outbox.archived', {value: result.archives.join('\n')}));
  if (result.rollback) lines.push(SdI18n.t(result.rollback.ok ? 'launcher.database.rolledBack' : 'launcher.database.rollbackFailed'));
  $('databaseResult').textContent = lines.join('\n');
}

function renderDatabaseOutboxes(outboxes) {
  const list = $('databaseOutboxes');
  list.replaceChildren();
  $('databaseArchiveApply').hidden = !outboxes.length;
  for (const row of outboxes.length ? outboxes : [{}]) {
    const entry = document.createElement('li');
    const configs = row.configs?.join(', ') || SdI18n.t('launcher.database.outbox.unknown');
    const counts = row.counts || {};
    const target = row.target;
    entry.textContent = row.path ? [
      SdI18n.t('launcher.database.outbox.file', {configs, path: row.path}),
      row.unreadable ? SdI18n.t('launcher.database.outbox.unreadable') :
        SdI18n.t('launcher.database.outbox.counts', counts),
      SdI18n.t('launcher.database.outbox.target', {value: target ?
        [target.host, target.port, target.name].filter(Boolean).join(' / ') : SdI18n.t('launcher.database.outbox.unknown')}),
      row.last_error && SdI18n.t('launcher.database.outbox.error', {value: row.last_error}),
    ].filter(Boolean).join(' · ') : SdI18n.t('launcher.database.outbox.empty');
    list.append(entry);
  }
}

async function runDatabaseAction(apply, archive = false) {
  if (!$('databaseForm').reportValidity() || !await ensureAdmin()) return;
  const payload = databasePayload();
  if (archive) payload.archive_outboxes = true;
  if (apply) {
    const old = JSON.stringify(state.database?.targets || {});
    const target = payload.mode === 'managed' ? SdI18n.t('launcher.database.managed') : `${payload.credential.host}:${payload.credential.port}/${payload.credential.database}`;
    const confirmKey = archive ? 'launcher.database.outbox.confirm' : 'launcher.database.confirm';
    const titleKey = archive ? 'launcher.database.outbox.apply' : 'launcher.database.apply';
    if (!await confirmAction(SdI18n.t(titleKey), SdI18n.t(confirmKey, {old, target}))) return;
  }
  const buttons = ['databaseTest', 'databaseApply', 'databaseArchiveApply', 'databaseRefresh'].map($);
  buttons.forEach(button => {button.disabled = true;});
  try {
    const result = await api(`/api/launcher/database/${apply ? 'apply' : 'test'}`, {method: 'POST', body: JSON.stringify(payload)});
    if (apply) {
      if (result.ok) {$('credentialPassword').value = ''; toast(SdI18n.t('launcher.credentials.saved'));}
      await loadDatabaseManagement();
      await refreshStatus();
    }
    showDatabaseResult(result);
  } catch (error) {
    $('databaseResult').textContent = error.message;
  } finally {
    buttons.forEach(button => {button.disabled = false;});
  }
}

$('databaseMode').onchange = databaseModeChanged;
$('databaseProfile').onchange = databaseProfileChanged;
$('databaseArchiveApply').onclick = () => runDatabaseAction(true, true);
$('databaseTest').onclick = () => runDatabaseAction(false);
$('databaseRefresh').onclick = loadDatabaseManagement;
$('databaseForm').addEventListener('submit', event => {event.preventDefault(); runDatabaseAction(true);});

function clearManagedCredentials() {
  $('managedCredentialsResult').textContent = '';
  $('managedCredentialsPanel').hidden = true;
  $('databaseAdminLink').hidden = true;
}

async function revealManagedCredentials() {
  if (!state.databaseAccess) return;
  $('databaseAdminLink').hidden = false;
  try {
    const result = await api('/api/launcher/database/credentials/reveal', {method: 'POST'});
    if (!state.databaseAccess || !$('credentialsPage').classList.contains('active')) return;
    $('managedCredentialsPanel').hidden = false;
    $('managedCredentialsResult').textContent = Object.entries(result.credentials).map(([account, row]) =>
      SdI18n.t('launcher.database.credentials.entry', {account, host: row.host, port: row.port,
        database: row.database, username: row.username, password: row.password})).join('\n\n');
  } catch (error) {
    if (state.databaseAccess && $('credentialsPage').classList.contains('active')) {
      $('managedCredentialsPanel').hidden = false;
      $('managedCredentialsResult').textContent = error.message;
    }
  }
}

$('managedCredentialsHide').onclick = clearManagedCredentials;
document.querySelectorAll('.nav, #lockButton').forEach(node => node.addEventListener('click', clearManagedCredentials));
SdI18n.onChange(() => {
  if (!state.database) return;
  const current = state.database;
  const binding = current.binding;
  $('databaseCurrent').textContent = current.error || (current.configuration_required ? SdI18n.t('launcher.database.configurationRequired') : current.legacy ? SdI18n.t('launcher.database.legacy') :
    binding?.mode === 'managed' ? SdI18n.t('launcher.database.managed') : SdI18n.t('launcher.database.external'));
  renderDatabaseOutboxes(current.outboxes || []);
  const newOpt = $('databaseProfile').options[0];
  if (newOpt && newOpt.value === '') newOpt.textContent = SdI18n.t('launcher.database.newProfile');
  if (current.last_result) showDatabaseResult(current.last_result);
});
