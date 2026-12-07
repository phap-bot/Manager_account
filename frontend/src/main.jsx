import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';

const url = new URL(window.location.href);
const oauthStatus = url.searchParams.get('oauth');
if (oauthStatus) {
  url.searchParams.delete('oauth');
  window.history.replaceState(null, '', url);
}

createRoot(document.querySelector('#root')).render(<App oauthStatus={oauthStatus} />);
