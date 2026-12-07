const loginForm = document.querySelector('#login');
const workspacePanel = document.querySelector('#workspace');
const message = document.querySelector('#message');

const labels = {
  connected: 'Tài khoản đã được kết nối.',
  signed_in: 'Đã đăng nhập workspace.',
  sso_linked: 'Đã liên kết phương thức đăng nhập.',
  sso_not_linked: 'Tài khoản này chưa liên kết với thành viên của workspace bạn chọn.',
  sso_identity_in_use: 'Tài khoản nền tảng đã liên kết với một người dùng khác.',
  denied: 'Bạn đã đóng hoặc từ chối yêu cầu cấp quyền.',
  invalid_credentials: 'Email, mật khẩu hoặc workspace không đúng.',
  login_rate_limited: 'Bạn đã thử đăng nhập nhiều lần. Hãy chờ một phút rồi thử lại.',
  platform_not_configured: 'Nền tảng cần được cấu hình trên máy chủ.',
  provider_permission_denied: 'Nền tảng chưa cấp quyền cho thao tác này.',
  provider_rate_limited: 'Nền tảng đang giới hạn lượt gọi. Hãy thử lại sau.',
  reconnect_required: 'Kết nối cần được cấp quyền lại.',
  provider_unavailable: 'Tạm thời chưa gọi được nền tảng.',
};

async function api(path, options) {
  const response = await fetch(path, options);
  if (response.status === 204) return null;
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || 'request_failed');
  return result;
}

function report(error) {
  message.textContent = labels[error.message] || `Thao tác chưa hoàn tất (${error.message}).`;
}

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function action(label, run) {
  const button = element('button', label);
  button.type = 'button';
  button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await run();
    } catch (error) {
      report(error);
    } finally {
      button.disabled = false;
    }
  });
  return button;
}

const platformNames = { facebook: 'Facebook', tiktok: 'TikTok' };

async function renderSignIn() {
  const platformOptions = document.querySelector('#sso-options');
  const providers = await api('/api/auth/sso');
  platformOptions.replaceChildren();
  for (const [platform, available] of Object.entries(providers)) {
    const button = action(`Đăng nhập bằng ${platformNames[platform]}`, async () => {
      if (!loginForm.elements.workspace.reportValidity()) return;
      const result = await api(`/api/auth/sso/${platform}/start`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ workspace: loginForm.elements.workspace.value }),
      });
      window.location.assign(result.authorization_url);
    });
    button.disabled = !available;
    platformOptions.append(button);
  }
}

async function render() {
  let session;
  try {
    session = await api('/api/auth/session');
  } catch (error) {
    if (error.message !== 'login_required') throw error;
    loginForm.hidden = false;
    workspacePanel.hidden = true;
    await renderSignIn();
    return;
  }
  loginForm.hidden = true;
  workspacePanel.hidden = false;
  document.querySelector('#identity').textContent = `${session.email} · ${session.workspace}`;
  const [platforms, connections, identities] = await Promise.all([
    api('/api/platforms'), api('/api/connections'), api('/api/auth/identities'),
  ]);
  const platformList = document.querySelector('#platforms');
  const identityList = document.querySelector('#login-identities');
  platformList.replaceChildren();
  identityList.replaceChildren();
  for (const [platform, info] of Object.entries(platforms)) {
    const name = platformNames[platform];
    if (identities.includes(platform)) {
      identityList.append(element('p', `Đã liên kết đăng nhập bằng ${name}`));
    } else if (info.login_configured) {
      identityList.append(action(`Liên kết đăng nhập ${name}`, async () => {
        const result = await api(`/api/auth/identities/${platform}/link`, { method: 'POST' });
        window.location.assign(result.authorization_url);
      }));
    } else {
      identityList.append(element('p', `${name} đang chờ cấu hình ứng dụng.`));
    }
    const card = element('article');
    card.append(element('strong', platform === 'facebook' ? 'Facebook Pages' : name),
      element('p', info.configured ? 'Sẵn sàng cấp quyền' : 'Chờ cấu hình ứng dụng'));
    card.append(element('code', info.redirect_uri));
    if (info.configured && session.role === 'admin') {
      card.append(element('br'), action(`Kết nối ${name}`, async () => {
        const result = await api(`/api/platforms/${platform}/authorize`, { method: 'POST' });
        window.location.assign(result.authorization_url);
      }));
    }
    platformList.append(card);
  }
  const connectionList = document.querySelector('#connections');
  connectionList.replaceChildren();
  if (!connections.length) connectionList.append(element('p', 'Chưa có tài khoản nào.'));
  for (const connection of connections) {
    const card = element('article');
    card.append(element('strong', `${connection.name} · ${connection.platform}`));
    if (connection.needs_reconnect) card.append(element('p', labels.reconnect_required));
    const output = element('pre');
    for (const account of connection.accounts) {
      card.append(element('p', account.name));
      if (!account.selected && session.role === 'admin') {
        card.append(action('Thêm Page vào workspace', async () => {
          await api(`/api/accounts/${account.id}/select`, { method: 'POST' });
          await render();
        }));
      } else if (account.can_read_posts) {
        card.append(action('Đọc bài gần đây', async () => {
          const result = await api(`/api/accounts/${account.id}/posts`);
          output.textContent = result.items.length
            ? result.items.map(post => post.text || post.external_id).join('\n\n')
            : 'Chưa có bài nào.';
        }));
      } else {
        card.append(element('p', account.needs_reconnect ? labels.reconnect_required : 'Chưa có quyền đọc bài.'));
      }
    }
    if (session.role === 'admin') {
      card.append(action('Ngắt kết nối', async () => {
        if (!window.confirm(`Ngắt kết nối ${connection.name}?`)) return;
        const result = await api(`/api/connections/${connection.id}/disconnect`, { method: 'POST' });
        message.textContent = result.provider_revoked
          ? 'Đã ngắt kết nối và thu hồi quyền trên nền tảng.'
          : 'Đã xóa kết nối cục bộ. Quyền trên nền tảng vẫn cần kiểm tra.';
        await render();
      }));
    }
    card.append(output);
    connectionList.append(card);
  }
}

loginForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData(loginForm));
  try {
    await api('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    loginForm.elements.password.value = '';
    message.textContent = '';
    await render();
  } catch (error) {
    report(error);
  }
});

document.querySelector('#logout').addEventListener('click', async () => {
  try {
    await api('/api/auth/logout', { method: 'POST' });
    message.textContent = '';
    document.querySelector('#connections').replaceChildren();
    await render();
  } catch (error) {
    report(error);
  }
});

const oauthStatus = new URLSearchParams(window.location.search).get('oauth');
if (oauthStatus) {
  message.textContent = labels[oauthStatus] || 'Chưa hoàn tất cấp quyền. Hãy thử kết nối lại.';
  history.replaceState(null, '', window.location.pathname);
}
render().catch(report);
