// LaunchOps web interface. All text from the server is inserted as text, never as HTML.
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); return e; };
let cfg, token, me = { groups: [] }, openSince = 0, timed = null;
const say = (t) => { $('note').textContent = t; clearTimeout(say.t); say.t = setTimeout(() => ($('note').textContent = ''), 7000); };
const isIn = (g) => me.groups.includes(g);
const when = (t) => new Date(t).toLocaleString();
const PLAIN = { COLLECTING: 'Collecting evidence', ESCALATED: 'Needs attention', TPM_REVIEW: 'Ready for TPM review', AWAITING_APPROVAL: 'Waiting for approval', AUTHORIZED: 'Release authorized', DEPLOYING: 'Deploying', VERIFYING: 'Checking the release', COMPLETE: 'Released and verified', FAILED: 'Failed', REJECTED: 'Rejected', TEST_COMPLETE: 'Test run finished (nothing released)' };
const tag = (s) => el('span', { className: 'tag ' + (['PASS', 'COMPLETE', 'approve'].includes(s) ? 'ok' : ['FAIL', 'FAILED', 'REJECTED', 'ESCALATED', 'reject'].includes(s) ? 'bad' : ''), textContent: PLAIN[s] || { PASS: 'Pass', FAIL: 'Fail', MISSING: 'Missing', approve: 'Approved', reject: 'Rejected' }[s] || s });

// ── sign-in: authorization code with PKCE; the token stays in memory for this tab session ──
const b64 = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=/g, '');
const home = location.origin + '/';
async function signIn() {
  const verifier = b64(crypto.getRandomValues(new Uint8Array(48))), state = b64(crypto.getRandomValues(new Uint8Array(16)));
  sessionStorage.setItem('pkce', JSON.stringify({ verifier, state, back: location.hash }));
  const challenge = b64(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
  location.href = `${cfg.signIn}/oauth2/authorize?` + new URLSearchParams({ response_type: 'code', client_id: cfg.clientId, redirect_uri: home, scope: 'openid email', state, code_challenge_method: 'S256', code_challenge: challenge });
}
function freshSignIn() { sessionStorage.removeItem('token'); location.href = `${cfg.signIn}/logout?` + new URLSearchParams({ client_id: cfg.clientId, logout_uri: home }); }
async function finishSignIn() {
  const q = new URLSearchParams(location.search), saved = JSON.parse(sessionStorage.getItem('pkce') || 'null');
  sessionStorage.removeItem('pkce');
  if (!q.get('code') || !saved || q.get('state') !== saved.state) return;
  const r = await fetch(`${cfg.signIn}/oauth2/token`, { method: 'POST', headers: { 'content-type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ grant_type: 'authorization_code', client_id: cfg.clientId, code: q.get('code'), redirect_uri: home, code_verifier: saved.verifier }) });
  if (r.ok) sessionStorage.setItem('token', (await r.json()).id_token);
  history.replaceState(null, '', home + (saved.back || ''));
}
async function api(method, path, body) {
  const r = await fetch(cfg.api + path, { method, headers: { authorization: token, 'content-type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 401) { sessionStorage.removeItem('token'); return signIn(); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || 'The request failed');
  return d;
}
const act = (fn, done) => async (e) => {
  const b = e?.currentTarget instanceof HTMLButtonElement ? e.currentTarget : e?.target?.querySelector?.('button.main'); e?.preventDefault?.(); if (b) b.disabled = true;
  try { await fn(e); if (done) say(done); await route(); } catch (x) { say(x.message); } finally { if (b) b.disabled = false; }
};
const field = (label, props = {}, type = 'input') => el('label', {}, label, el(type, props));

// ── list and new launch ──
async function list() {
  const d = await api('GET', '/launches'); start(d);
  const target = Object.entries(d.targets)[0];
  const form = el('form', { onsubmit: act(async (e) => {
    const f = Object.fromEntries(new FormData(e.target));
    const { test, ...body } = f;
    const r = await api('POST', '/launches', { ...body, policy_mode: test ? 'test' : 'enforced', idempotency_key: form.dataset.key, config: {} });
    location.hash = r.launch_id;
  }) },
    field('Application', { name: 'app', required: true, value: target[0].split('/')[1] }), field('Repository', { name: 'repo', required: true, readOnly: true, value: target[0] }),
    field('Environment', { name: 'environment', readOnly: true, value: target[1].environment }), field('Full commit ID', { name: 'commit', required: true, pattern: '[0-9a-f]{40}', title: '40 characters: 0-9 and a-f' }),
    field('Technical owner email', { name: 'technical_owner', type: 'email', required: true }), field('Business owner email', { name: 'business_owner', type: 'email', required: true }),
    el('label', { className: 'row' }, el('input', { type: 'checkbox', name: 'test', style: 'width:auto;margin:0' }), 'Test run: one person may hold several roles, and nothing can be released'),
    el('button', { className: 'main' }, 'Submit launch'));
  form.dataset.key = crypto.randomUUID();
  $('main').replaceChildren(el('h1', {}, 'Launches'),
    d.launches.length ? el('section', { className: 'scroll' }, el('table', {}, el('tr', {}, ['Application', 'Version', 'Status', 'Updated'].map((h) => el('th', {}, h))),
      d.launches.map((l) => el('tr', {}, el('td', {}, el('a', { href: '#' + l.launch_id }, l.app), l.policy_mode === 'test' ? el('span', { className: 'soft' }, ' (test run)') : ''), el('td', {}, el('code', {}, l.commit.slice(0, 8))), el('td', {}, tag(l.state)), el('td', { className: 'soft' }, when(l.updated_at)))))) : el('p', { className: 'soft' }, 'No launches yet. Submit the first one below.'),
    el('section', {}, el('details', { open: !d.launches.length }, el('summary', {}, 'New launch'), form)));
}

// ── one launch ──
const KINDS = { R02: ['acceptance_criteria', 'criteria_confirmation'], R08: ['data_inventory'], R11: ['rollback_runbook', 'rollback_walkthrough'] };
const EXAMPLE = { acceptance_criteria: { criteria: [{ metric: '', target: '' }, { metric: '', target: '' }, { metric: '', target: '' }] }, data_inventory: { fields: [{ name: '', classification: '', retention: '' }] }, rollback_runbook: { previous_version: '', owner: '', steps: ['', '', ''] } };
const LABEL = { acceptance_criteria: 'Acceptance criteria', criteria_confirmation: 'Confirm the criteria (business owner)', data_inventory: 'Data inventory', rollback_runbook: 'Rollback runbook', rollback_walkthrough: 'Confirm a walkthrough of the runbook' };
async function show(id) {
  const d = await api('GET', '/launches/' + id), l = d.launch, base = '/launches/' + id; start(d);
  const post = (path, body, done) => act(() => api('POST', base + path, body), done);
  const newest = (kind) => d.evidence.filter((e) => e.kind === kind).at(-1);
  const passed = d.requirements.filter((r) => r.status === 'PASS').length;
  const openStates = ['COLLECTING', 'ESCALATED', 'TPM_REVIEW', 'AWAITING_APPROVAL'].includes(l.state);
  const parts = [el('p', {}, el('a', { href: '#' }, '← All launches')), el('h1', {}, l.app), el('p', { className: 'row' }, tag(l.state), l.policy_mode === 'test' && el('span', { className: 'tag' }, 'Test run: cannot release'), el('span', { className: 'soft' }, `Version ${l.commit.slice(0, 8)} for ${l.environment}. ${passed} of ${d.requirements.length} requirements pass. Claude budget used or set aside: $${d.spend_usd.toFixed(2)} of $2.00.`))];

  if (d.concerns.length) parts.push(el('section', {}, el('h2', {}, `Open concerns (${d.concerns.length})`), d.concerns.map((c) => el('div', {}, el('p', {}, el('strong', {}, c.requirement + ' '), c.message, c.quote && el('span', { className: 'soft' }, ` Quoted: “${c.quote}”${c.quote_found ? '' : ' (these words are not in the document)'}`)),
    isIn('tpm') && openStates && el('button', { onclick: act(async () => { const reason = prompt('Why is this resolved? Your name and reason are recorded.'); if (reason === null) throw new Error('Nothing was changed'); await api('POST', `${base}/concerns/${c.concern_id}`, { reason }); }, 'Concern closed') }, 'Close with a reason')))));

  if (l.state === 'TPM_REVIEW' && isIn('tpm')) parts.push(el('section', {}, el('h2', {}, 'Your decision'), el('p', {}, 'Every requirement passes. Check the evidence below, then decide.'), el('div', { className: 'row' }, el('button', { className: 'main', onclick: post('/review', { decision: 'route' }, 'Sent to approvers') }, 'Send to approvers'), el('button', { onclick: post('/review', { decision: 'return', note: '' }, 'Returned') }, 'Return for more work'), el('button', { className: 'danger', onclick: act(async () => { if (!confirm('Reject this launch? It cannot be reopened.')) throw new Error('Nothing was changed'); await api('POST', base + '/review', { decision: 'reject' }); }, 'Rejected') }, 'Reject'))));

  if (d.approvals.decisions.length || l.state === 'AWAITING_APPROVAL') {
    const roles = d.approvals.roles.map((role) => { const x = d.approvals.decisions.find((y) => y.role === role); const mine = l.state === 'AWAITING_APPROVAL' && !x && isIn(role + '_approver');
      return el('tr', {}, el('td', {}, role[0].toUpperCase() + role.slice(1)), el('td', {}, x ? tag(x.decision) : 'Waiting', x && el('span', { className: 'soft' }, ` ${x.email}, ${when(x.at)}`), mine && el('div', { className: 'row' },
        ['approve', 'reject'].map((decision) => el('button', { className: decision === 'approve' ? 'main' : 'danger', onclick: act(async () => { try { await api('POST', base + '/approvals', { role, decision, fingerprint: d.fingerprint }); } catch (x) { if (/sign in again/.test(x.message) && confirm('Approvals need a recent sign-in. Sign in again now?')) return freshSignIn(); throw x; } }, 'Decision recorded') }, decision === 'approve' ? 'Approve this release' : 'Reject'))))); });
    parts.push(el('section', {}, el('h2', {}, 'Approvals'), el('p', { className: 'soft' }, 'Each approval covers exactly this release: ', el('code', {}, d.fingerprint)), el('div', { className: 'scroll' }, el('table', {}, roles))));
  }

  parts.push(el('section', {}, el('h2', {}, 'Readiness requirements'), el('div', { className: 'scroll' }, el('table', {}, el('tr', {}, ['', 'Requirement', 'Result', 'Jira'].map((h) => el('th', {}, h))),
    d.requirements.map((r) => el('tr', {}, el('td', { className: 'soft' }, r.id), el('td', {}, r.name, el('div', { className: 'soft' }, r.reasons.join('; ') || 'Owner: ' + r.owner), d.evidence.filter((e) => e.requirement === r.id).slice(-3).map((e) => el('details', {}, el('summary', {}, `${LABEL[e.kind] || e.kind.replaceAll('_', ' ')} (${e.source === 'machine' ? 'automated test' : e.submitted_by})`), el('pre', {}, JSON.stringify(e.data, null, 1))))), el('td', {}, tag(r.status)), el('td', {}, d.jira.filter((j) => j.requirement === r.id && j.key).map((j) => el('div', { className: 'soft' }, j.key + (j.type === 'defect' ? (j.verified ? ' (fixed)' : ' (defect)') : ''))))))))));

  if (openStates) {
    const box = el('textarea', { name: 'data', value: JSON.stringify(EXAMPLE.acceptance_criteria, null, 1) });
    const pick = el('select', { onchange: () => { const c = pick.value in EXAMPLE; box.parentElement.hidden = !c; if (c) box.value = JSON.stringify(newest(pick.value)?.data || EXAMPLE[pick.value], null, 1); } }, Object.values(KINDS).flat().map((k) => el('option', { value: k }, LABEL[k])));
    parts.push(el('section', {}, el('details', {}, el('summary', {}, 'Add evidence'), el('p', { className: 'soft' }, 'Test results can only come from the automated tester. New evidence cancels existing approvals.'), el('label', {}, 'Kind', pick), el('label', {}, 'Content', box), el('button', { className: 'main', onclick: act(async () => {
      const kind = pick.value, of = { criteria_confirmation: 'acceptance_criteria', rollback_walkthrough: 'rollback_runbook' }[kind]; let data;
      if (of) { if (!newest(of)) throw new Error('There is nothing to confirm yet'); data = { confirms_sha256: newest(of).sha256 }; } else { try { data = JSON.parse(box.value); } catch { throw new Error('The content is not valid JSON'); } }
      await api('POST', base + '/evidence', { requirement: Object.keys(KINDS).find((r) => KINDS[r].includes(kind)), kind, data }); }, 'Evidence added') }, 'Add')),
      isIn('tpm') && el('details', {}, el('summary', {}, 'Use a different version'), el('p', { className: 'soft' }, 'After a fix, enter the new commit. Testing starts again and approvals are cancelled.'), el('form', { onsubmit: act(async (e) => api('POST', base + '/release', { commit: new FormData(e.target).get('commit') }), 'Version changed') }, field('Full commit ID', { name: 'commit', required: true, pattern: '[0-9a-f]{40}' }), el('button', { className: 'main' }, 'Change version')))));
  }
  if (isIn('tpm')) {
    const options = [['full','Full launch'],['limited','Limited rollout'],['exclude_feature','Exclude feature'],['delay','Delay']];
    const defs = [['delay_days','Delay (days)'],['delay_cost_per_day','Delay cost / day ($)'],['remediation_cost','Remediation ($)'],['incident_probability_pct','Incident probability (%)'],['incident_impact','Incident impact ($)'],['customers_affected','Customers affected']];
    const result = el('div', {className:'scroll'});
    const form = el('form', {onsubmit: async e => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const values = Object.fromEntries(options.map(([k])=>[k, {...Object.fromEntries(defs.map(([n])=>[n, f.get(k+'_'+n)==='' ? null : Number(f.get(k+'_'+n))])), assumptions:f.get(k+'_assumptions')}]));
      try {
        const r = await api('POST', base+'/scenarios', {options:values});
        result.replaceChildren(el('h3',{},'Advisory recommendation: '+(options.find(([k])=>k===r.recommendation)?.[1]||'More information needed')),
          el('p',{},r.rationale),
          el('table',{},el('tr',{},['Option','Eligibility','Estimated cost','Customers affected'].map(x=>el('th',{},x))),
            r.options.map(x=>el('tr',{},el('td',{},x.label),el('td',{},x.eligibility+' — '+x.reason),el('td',{},x.estimated_cost_usd===null?'Not estimated':x.estimated_cost_usd.toLocaleString('en-US',{style:'currency',currency:'USD'})),el('td',{},x.inputs.customers_affected??'Unknown')))),
          el('p',{className:'soft'},r.cost_formula+'. '+r.limitations));
      } catch(x) {result.replaceChildren(el('p',{},x.message));}
    }}, options.map(([k,label])=>el('fieldset',{},el('legend',{},label),defs.map(([n,name])=>field(name,{name:k+'_'+n,type:'number',min:0,max:n==='incident_probability_pct'?100:1e12,step:n==='customers_affected'?1:'any',placeholder:'Unknown'})),field('Estimate assumptions / evidence reference',{name:k+'_assumptions',maxLength:1000}))),el('button',{className:'main',type:'submit'},'Compare scenarios'));
    parts.push(el('section',{},el('details',{},el('summary',{},'Business impact and launch alternatives'),el('p',{className:'soft'},'Enter estimates from the business owner. Empty fields stay unknown. No scenario can override a failed release gate.'),form,result)));
  }
  parts.push(el('section', {}, el('details', {}, el('summary', {}, 'Measured so far'), el('table', {}, Object.entries(d.metrics).map(([k, v]) => el('tr', {}, el('td', {}, k.replaceAll('_', ' ')), el('td', {}, v ?? 'not measured yet')))))));
  if (d.deployment) parts.push(el('section', {}, el('h2', {}, 'Release check'), el('table', {}, Object.entries(d.deployment.checks).map(([k, v]) => el('tr', {}, el('td', {}, k.replaceAll('_', ' ')), el('td', {}, tag(v ? 'PASS' : 'FAIL')))))));
  if (d.closed_concerns.length) parts.push(el('section', {}, el('details', {}, el('summary', {}, `Closed concerns (${d.closed_concerns.length})`), d.closed_concerns.map((c) => el('p', {}, `${c.requirement}: ${c.message} `, el('span', { className: 'soft' }, `Closed by ${c.closed_by}: ${c.reason}`))))));
  parts.push(el('section', {}, el('details', {}, el('summary', {}, `Audit log (${d.audit.length} entries, ${d.audit_intact ? 'intact' : 'ALTERED'})`), el('div', { className: 'scroll' }, el('table', {}, d.audit.toReversed().map((a) => el('tr', {}, el('td', { className: 'soft' }, when(a.at)), el('td', {}, a.action.replaceAll('_', ' ').toLowerCase()), el('td', {}, a.actor), el('td', {}, el('code', {}, JSON.stringify(a.detail))))))))));
  $('main').replaceChildren(...parts);
  if (timed !== id) { flushTime(); timed = id; openSince = document.hidden ? 0 : Date.now(); }
}

// Records only the time this page is open and visible, for the business value measurement.
let seen = 0;
const pause = () => { if (openSince) seen += Date.now() - openSince; openSince = 0; };
function flushTime() { pause(); const s = Math.min(14400, Math.round(seen / 1000)), id = timed; seen = 0; timed = null; if (id && s >= 5) fetch(`${cfg.api}/launches/${id}/time`, { method: 'POST', keepalive: true, headers: { authorization: token, 'content-type': 'application/json' }, body: JSON.stringify({ seconds: s, activity: 'page open', method: 'launchops' }) }).catch(() => {}); }
document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); else if (timed) openSince = Date.now(); });
addEventListener('pagehide', flushTime);

function start(d) {
  if (d.me) me = d.me;
  $('who').textContent = me.email ? `${me.email} · ${me.groups.join(', ').replaceAll('_', ' ') || 'no role'}` : '';
  $('out').hidden = false; $('banner').hidden = !d.suspended; $('banner').textContent = 'LaunchOps is suspended. Nothing can be approved or released.';
  const b = $('suspend'); b.hidden = d.suspended && !isIn('tpm'); b.textContent = d.suspended ? 'Resume' : 'Suspend everything';
  b.onclick = act(async () => { const reason = prompt(d.suspended ? 'Why is it safe to resume?' : 'Why are you suspending LaunchOps?'); if (reason === null) throw new Error('Nothing was changed'); await api('POST', d.suspended ? '/resume' : '/suspend', { reason }); });
}
async function route() {
  const id = location.hash.slice(1);
  try { if (!me.email) start(await api('GET', '/launches')); if (/^L[0-9a-f]{12}$/.test(id)) await show(id); else { flushTime(); await list(); } } catch (x) { $('main').replaceChildren(el('p', {}, x.message), el('button', { onclick: () => location.reload() }, 'Try again')); }
}
cfg = await (await fetch('config.json')).json();
$('out').onclick = freshSignIn;
if (location.search) await finishSignIn();
token = sessionStorage.getItem('token');
if (!token) $('main').replaceChildren(el('section', {}, el('h1', {}, 'LaunchOps'), el('p', {}, 'Release assurance for AI applications.'), el('button', { className: 'main', onclick: signIn }, 'Sign in')));
else { addEventListener('hashchange', route); await route(); }
