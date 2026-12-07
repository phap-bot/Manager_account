import { useCallback, useEffect, useState } from 'react';
import { messageFor, post, request } from './api.js';
import Login from './components/Login.jsx';
import Workspace from './components/Workspace.jsx';

export default function App({ oauthStatus }) {
  const [view, setView] = useState(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState(() => oauthStatus ? messageFor(oauthStatus) : '');
  const reportError = (error) => setMessage(messageFor(error.message));

  const refresh = useCallback(async () => {
    let session;
    try {
      session = await request('/api/auth/session');
    } catch (error) {
      if (error.message !== 'login_required') throw error;
      setView({ providers: await request('/api/auth/sso') });
      return;
    }
    const [platforms, connections, identities] = await Promise.all([
      request('/api/platforms'), request('/api/connections'), request('/api/auth/identities'),
    ]);
    setView({ session, platforms, connections, identities });
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      await refresh();
    } catch (error) {
      setMessage(messageFor(error.message));
    } finally {
      setLoading(false);
    }
  }, [refresh]);

  useEffect(() => { void load(); }, [load]);

  async function logIn(values) {
    await post('/api/auth/login', values);
    setMessage('');
    await refresh();
  }

  async function logOut() {
    await post('/api/auth/logout');
    setView(null);
    setMessage('');
    await refresh();
  }

  return (
    <main>
      <h1>Kết nối tài khoản</h1>
      <p className="status" role="status" aria-live="polite">{message}</p>
      {loading && <p>Đang tải workspace…</p>}
      {!loading && !view && <button onClick={load}>Thử lại</button>}
      {!loading && view && !view.session && (
        <Login providers={view.providers} onLogin={logIn} onError={reportError} />
      )}
      {view?.session && (
        <Workspace view={view} onLogout={logOut} onRefresh={refresh} onError={reportError} onStatus={setMessage} />
      )}
    </main>
  );
}
