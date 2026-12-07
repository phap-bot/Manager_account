export const platformNames = { facebook: 'Facebook', tiktok: 'TikTok' };

const messages = {
  connected: 'Tài khoản đã được kết nối.',
  signed_in: 'Đã đăng nhập workspace.',
  sso_linked: 'Đã liên kết phương thức đăng nhập.',
  sso_not_linked: 'Tài khoản này chưa liên kết với thành viên của workspace bạn chọn.',
  sso_identity_in_use: 'Tài khoản nền tảng đã liên kết với một người dùng khác.',
  denied: 'Bạn đã đóng hoặc từ chối yêu cầu cấp quyền.',
  invalid_credentials: 'Email, mật khẩu hoặc workspace không đúng.',
  login_rate_limited: 'Bạn đã thử đăng nhập nhiều lần. Hãy chờ một phút rồi thử lại.',
  invalid_origin: 'Hãy mở ứng dụng bằng đúng địa chỉ đã cấu hình.',
  platform_not_configured: 'Nền tảng cần được cấu hình trên máy chủ.',
  provider_permission_denied: 'Nền tảng chưa cấp quyền cho thao tác này.',
  provider_rate_limited: 'Nền tảng đang giới hạn lượt gọi. Hãy thử lại sau.',
  reconnect_required: 'Kết nối cần được cấp quyền lại.',
  provider_unavailable: 'Tạm thời chưa gọi được nền tảng.',
  backend_unavailable: 'Chưa kết nối được backend. Kiểm tra FastAPI đang chạy rồi thử lại.',
};

export function messageFor(code) {
  return Object.hasOwn(messages, code) ? messages[code] : 'Chưa hoàn tất thao tác. Hãy thử lại.';
}

export async function request(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error('backend_unavailable');
  }
  if (response.status === 204) return null;
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('backend_unavailable');
  }
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || 'request_failed');
  return payload;
}

export function post(path, payload) {
  if (payload === undefined) return request(path, { method: 'POST' });
  return request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function openAuthorization(path, payload) {
  const result = await post(path, payload);
  window.location.assign(result.authorization_url);
}
