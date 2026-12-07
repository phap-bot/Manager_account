import { useState } from 'react';
import { messageFor, openAuthorization, platformNames, post, request } from '../api.js';
import ActionButton from './ActionButton.jsx';

function Account({ account, isAdmin, onRefresh, onError }) {
  const [posts, setPosts] = useState(null);

  return (
    <li>
      <strong>{account.name}</strong>
      <div className="actions">
        {!account.selected && isAdmin ? (
          <ActionButton onError={onError} action={async () => {
            await post(`/api/accounts/${account.id}/select`);
            await onRefresh();
          }}>Thêm Page vào workspace</ActionButton>
        ) : account.can_read_posts ? (
          <ActionButton onError={onError} action={async () => {
            const result = await request(`/api/accounts/${account.id}/posts`);
            setPosts(result.items);
          }}>Đọc bài gần đây</ActionButton>
        ) : (
          <p className="muted">{account.needs_reconnect ? messageFor('reconnect_required') : 'Chưa có quyền đọc bài.'}</p>
        )}
      </div>
      {posts && (posts.length ? (
        <ul className="posts">
          {posts.map((item) => <li key={item.external_id}>{item.text || item.external_id}</li>)}
        </ul>
      ) : <p>Chưa có bài nào.</p>)}
    </li>
  );
}

export default function Workspace({ view, onLogout, onRefresh, onError, onStatus }) {
  const { session, platforms, connections, identities } = view;
  const isAdmin = session.role === 'admin';

  return (
    <>
      <div className="session">
        <p className="muted">{session.email} · {session.workspace}</p>
        <ActionButton onError={onError} action={onLogout}>Đăng xuất</ActionButton>
      </div>

      <section aria-labelledby="identity-title">
        <h2 id="identity-title">Phương thức đăng nhập</h2>
        <div className="panel">
          {Object.entries(platforms).map(([ platform, info ]) => (
            <div className="identity" key={platform}>
              <strong>{platformNames[platform]}</strong>
              {identities.includes(platform) ? <span>Đã liên kết</span> : info.login_configured ? (
                <ActionButton onError={onError} action={() => openAuthorization(`/api/auth/identities/${platform}/link`)}>
                  Liên kết đăng nhập {platformNames[platform]}
                </ActionButton>
              ) : <span className="muted">Chờ cấu hình ứng dụng</span>}
            </div>
          ))}
        </div>
      </section>

      <section aria-labelledby="platform-title">
        <h2 id="platform-title">Nền tảng</h2>
        <div className="platforms">
          {Object.entries(platforms).map(([ platform, info ]) => {
            const name = platform === 'facebook' ? 'Facebook Pages' : platformNames[platform];
            return (
              <article className="panel" key={platform}>
                <h3>{name}</h3>
                <p className="muted">{info.configured ? 'Sẵn sàng cấp quyền' : 'Chờ cấu hình ứng dụng'}</p>
                <code>{info.redirect_uri}</code>
                {info.configured && isAdmin && (
                  <div className="actions">
                    <ActionButton onError={onError} action={() => openAuthorization(`/api/platforms/${platform}/authorize`)}>
                      Kết nối {name}
                    </ActionButton>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      </section>

      <section aria-labelledby="connections-title">
        <h2 id="connections-title">Tài khoản đã kết nối</h2>
        {!connections.length && <p className="muted">Chưa có tài khoản nào.</p>}
        {connections.map((connection) => (
          <article className="panel connection" key={connection.id}>
            <h3>{connection.name} · {platformNames[connection.platform]}</h3>
            {connection.needs_reconnect && <p>{messageFor('reconnect_required')}</p>}
            {connection.accounts.length > 0 && (
              <ul className="accounts">
                {connection.accounts.map((account) => (
                  <Account key={account.id} account={account} isAdmin={isAdmin} onRefresh={onRefresh} onError={onError} />
                ))}
              </ul>
            )}
            {isAdmin && (
              <ActionButton onError={onError} action={async () => {
                if (!window.confirm(`Ngắt kết nối ${connection.name}?`)) return;
                const result = await post(`/api/connections/${connection.id}/disconnect`);
                onStatus(result.provider_revoked
                  ? 'Đã ngắt kết nối và thu hồi quyền trên nền tảng.'
                  : 'Đã xóa kết nối cục bộ. Quyền trên nền tảng vẫn cần kiểm tra.');
                await onRefresh();
              }}>Ngắt kết nối</ActionButton>
            )}
          </article>
        ))}
      </section>
    </>
  );
}
