const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has('token')) {
  sessionStorage.setItem('vc-token', fragment.get('token'));
  history.replaceState(null, '', '/');
}
const token = sessionStorage.getItem('vc-token') || '';
const $ = id => document.getElementById(id);
let initial = true, nextPrompt = '';
function status(text, error = false) {
  $('status').textContent = text; $('status').classList.toggle('error', error);
}
async function api(path, data) {
  const response = await fetch(path, {method: data ? 'POST' : 'GET',
    headers: {'X-VC-Token': token, ...(data ? {'Content-Type': 'application/json'} : {})},
    ...(data ? {body: JSON.stringify(data)} : {})});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || '操作未完成');
  return body;
}
function fillConfig(c) {
  $('vault-list').value = c.vault;
  $('vault').value = c.vault; $('folder').value = c.folder;
  $('read-property').value = c.read_property; $('proxy').value = c.proxy || '';
  $('goals').value = c.goals || '';
}
function config(vault = $('vault').value) {
  return {vault, folder: $('folder').value, read_property: $('read-property').value,
    proxy: $('proxy').value.trim(), goals: $('goals').value.trim()};
}
async function load() {
  const s = await api('/api/status');
  if (initial) {
    for (const v of s.vaults) {
      const o = document.createElement('option'); o.value = v.path;
      o.textContent = v.name + ' · ' + v.path; $('vault-list').append(o);
    }
    if (s.config) fillConfig(s.config);
    else if (s.vaults.length === 1) {
      $('vault-list').value = s.vaults[0].path; $('vault').value = s.vaults[0].path;
    }
    for (const c of s.obsidian.choices) {
      const o = document.createElement('option'); o.value = c.id; o.textContent = c.label;
      $('install-target').append(o);
    }
    if (s.obsidian.recommended) $('install-target').value = s.obsidian.recommended;
    $('new-vault').value = s.obsidian.default_vault;
    $('download-options').open = !s.obsidian.detected;
    initial = false;
  }
  $('obsidian-status').textContent = s.obsidian.system + ' · ' + s.obsidian.machine + '。' +
    (s.obsidian.detected ? '已在常见位置发现 Obsidian，可以直接选库。' :
      '未在常见位置发现 Obsidian；如已自行安装，可继续选库，否则使用下方官方下载入口。');
  for (const site of ['xiaohongshu', 'youtube']) {
    const a = s.logins[site];
    $(site + '-status').textContent = a.message || ({saved: '已保存会话，采集时验证',
      waiting: '等待本人登录', opening: '正在打开', not_connected: '尚未连接', error: '请重新登录'}[a.status] || a.status);
  }
  $('count').textContent = s.config ? 'A级 ' + s.notes.filter(n => n.grade === 'A').length +
    ' 条 · B级 ' + s.notes.filter(n => n.grade === 'B').length + ' 条' : '尚未选择库';
  return s;
}
async function task(id) {
  for (;;) {
    await new Promise(r => setTimeout(r, 1500));
    const t = await api('/api/tasks/' + id);
    if (t.status === 'done') return t.result;
    if (t.status === 'failed') throw new Error(t.error);
  }
}
async function action(button, fn) {
  button.disabled = true;
  try { await fn(); } catch (e) { status(e.message, true); }
  finally { button.disabled = false; }
}
$('resolve-installer').onclick = () => action($('resolve-installer'), async () => {
  $('installer-link').hidden = true;
  status('正在向 Obsidian 官方发布源查询稳定安装包…');
  const r = await api('/api/obsidian-release?target=' + encodeURIComponent($('install-target').value));
  $('installer-result').textContent = r.version + ' · ' + r.name;
  $('installer-link').href = r.url; $('installer-link').hidden = false;
  status('已匹配官方安装包，点击下载后按系统提示安装。');
});
$('install-target').onchange = () => { $('installer-link').hidden = true; $('installer-result').textContent = ''; };
$('vault-list').onchange = e => { if (e.target.value) $('vault').value = e.target.value; };
for (const [id, field, parent] of [['pick-vault', 'vault', false], ['pick-parent', 'new-vault', true]]) {
  $(id).onclick = () => action($(id), async () => {
    status('请在系统对话框选择文件夹。');
    const t = await api('/api/vault/pick', {}), r = await task(t.task);
    if (r.path) {
      $(field).value = r.path + (parent ? '/视频笔记库' : '');
      status(parent ? '已选择上级文件夹，可以修改新库名称后创建。' : '已选择库，点击保存位置继续。');
    } else status('已取消选择。');
  });
}
$('create-vault').onclick = () => action($('create-vault'), async () => {
  const r = await api('/api/vault/create', config($('new-vault').value)); fillConfig(r.config);
  await load(); status('新库已创建并配置。首次请在 Obsidian 库管理器选择“打开本地仓库”，并选中这个文件夹。');
});
$('copy-vault').onclick = () => action($('copy-vault'), async () => {
  if (!$('vault').value) throw new Error('请先选择或创建库。');
  await navigator.clipboard.writeText($('vault').value); status('库路径已复制。');
});
$('config-form').onsubmit = e => {
  e.preventDefault(); action(e.submitter, async () => {
    await api('/api/config', config()); await load();
    status('保存位置已就绪。可以按需登录平台，或直接测试公开字幕。');
  });
};
document.querySelectorAll('[data-login]').forEach(b => b.onclick = () => action(b, async () => {
  await api('/api/login/start', {platform: b.dataset.login});
  status('请在独立窗口完成登录，再返回点击“保存此会话”。'); await load();
}));
document.querySelectorAll('[data-finish]').forEach(b => b.onclick = () => action(b, async () => {
  await api('/api/login/finish', {platform: b.dataset.finish});
  status('正在保存本机会话，稍后请测试一条链接。'); await load();
}));
for (const [id, kind] of [['browser-install', 'browser'], ['asr-install', 'asr']]) {
  $(id).onclick = () => action($(id), async () => {
    status(kind === 'asr' ? '正在准备本地转写，首次下载模型可能需要几分钟…' : '正在下载独立登录浏览器，首次准备可能需要几分钟…');
    const t = await api('/api/components', {kind}); await task(t.task);
    status('组件已准备完成。'); await load();
  });
}
$('prepare-form').onsubmit = e => {
  e.preventDefault(); action(e.submitter, async () => {
    status('正在后台提取正文。请保留这个窗口，可继续使用其他应用。');
    const t = await api('/api/prepare', {url: $('url').value.trim()}), r = await task(t.task);
    $('result').hidden = false;
    $('result').textContent = '已取得：' + r.title + '\n' + r.segments + ' 个文字片段\n来源：' + r.subtitle_kind +
      '\n\n下一步：将下方任务交给安装了本Skill的AI客户端，生成摘要、分类理由与分章笔记。';
    nextPrompt = '使用 video-collect-share 技能，先运行 doctor 读取我的应用方向，按技能中的分类与整理规则处理任务目录 ' +
      r.job + ' 的 source.json。完整阅读正文，生成 draft.json，再验证并保存到我选定的 Obsidian 库。A级需具体近期用途或本人指定依据；未知用途默认B级。保留核心启示、分章全文和已读勾选。不改其他工具和已有阅读状态。';
    $('copy-prompt').hidden = false; status('正文准备完成，尚未写入笔记。请继续交给 AI 整理。');
  });
};
$('copy-prompt').onclick = () => action($('copy-prompt'), async () => {
  await navigator.clipboard.writeText(nextPrompt); status('已复制。粘贴到安装了本Skill的AI客户端即可继续。');
});
$('refresh-index').onclick = () => action($('refresh-index'), async () => {
  await api('/api/refresh', {}); await load(); status('目录阅读状态已刷新，原笔记和手写内容保持不变。');
});
load().then(s => status(s.config ? '已载入配置，可继续测试链接。' : '准备 Obsidian 并选择笔记库，配置仅保存在本机。')).catch(e => status(e.message, true));
setInterval(() => load().catch(() => {}), 3500);
