import React, { useState } from 'react';
import { Lock, Unlock, X } from 'lucide-react';
import { getApiToken, setApiToken } from '../services/api';
import wsService from '../services/websocket';

/**
 * Minimal in-memory operator session token control.
 * - Never reads credentials from VITE_* env vars or localStorage.
 * - Never embeds or hardcodes tokens in the frontend bundle.
 */
export default function OperatorAuthBar({ onAuthenticated }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [hasToken, setHasToken] = useState(() => Boolean(getApiToken()));

  const applyToken = (e) => {
    e.preventDefault();
    const cleaned = draft.trim();
    setApiToken(cleaned);
    setHasToken(Boolean(cleaned));
    setDraft('');
    setOpen(false);
    wsService.connect().catch(() => {});
    if (onAuthenticated) onAuthenticated(Boolean(cleaned));
  };

  const clearToken = () => {
    setApiToken('');
    setHasToken(false);
    wsService.disconnect();
    if (onAuthenticated) onAuthenticated(false);
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="hw-btn tiny"
        title="Set operator session token (in memory only, cleared on reload)"
        aria-label="Operator authentication"
      >
        {hasToken ? <Unlock size={11} /> : <Lock size={11} />}
        {hasToken ? 'Session active' : 'Sign in'}
      </button>
    );
  }

  return (
    <form
      onSubmit={applyToken}
      className="flex items-center gap-1.5"
      aria-label="Operator session token form"
    >
      <input
        type="password"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        placeholder="API access token"
        className="glass-input"
        style={{ padding: '4px 8px', fontSize: '11px', width: '150px' }}
        autoComplete="off"
        autoFocus
      />
      <button type="submit" className="hw-btn tiny">Apply</button>
      {hasToken && (
        <button type="button" onClick={clearToken} className="hw-btn tiny">Clear</button>
      )}
      <button
        type="button"
        onClick={() => setOpen(false)}
        className="hw-btn tiny"
        aria-label="Close authentication prompt"
      >
        <X size={11} />
      </button>
    </form>
  );
}
