import { useState } from 'react';

export default function ActionButton({ action, onError, disabled = false, children }) {
  const [pending, setPending] = useState(false);

  async function run() {
    setPending(true);
    try {
      await action();
    } catch (error) {
      onError(error);
    } finally {
      setPending(false);
    }
  }

  return <button type="button" onClick={run} disabled={disabled || pending}>{children}</button>;
}
