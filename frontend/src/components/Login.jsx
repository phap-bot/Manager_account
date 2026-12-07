import { useRef, useState } from 'react';
import { openAuthorization, platformNames } from '../api.js';
import ActionButton from './ActionButton.jsx';

export default function Login({ providers, onLogin, onError }) {
  const workspace = useRef(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    setSubmitting(true);
    try {
      await onLogin(Object.fromEntries(new FormData(form)));
      form.elements.password.value = '';
    } catch (error) {
      onError(error);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="panel" onSubmit={submit} aria-labelledby="login-title">
      <h2 id="login-title">Đăng nhập workspace</h2>
      <label>
        Workspace
        <input ref={workspace} name="workspace" defaultValue="internal" pattern="[a-z0-9][a-z0-9\-]*" maxLength={64} required />
      </label>
      <div className="actions">
        {Object.entries(providers).map(([platform, available]) => (
          <ActionButton key={platform} disabled={!available || submitting} onError={onError} action={() => {
            if (!workspace.current.reportValidity()) return;
            return openAuthorization(`/api/auth/sso/${platform}/start`, { workspace: workspace.current.value });
          }}>
            Đăng nhập bằng {platformNames[platform]}
          </ActionButton>
        ))}
      </div>
      {Object.values(providers).every((available) => !available) && (
        <p className="muted">Đăng nhập qua nền tảng đang chờ cấu hình ứng dụng.</p>
      )}
      <h2>Tài khoản nội bộ</h2>
      <label>Email<input name="email" type="email" autoComplete="username" required /></label>
      <label>Mật khẩu<input name="password" type="password" autoComplete="current-password" required /></label>
      <button type="submit" disabled={submitting}>Đăng nhập nội bộ</button>
    </form>
  );
}
