import React, { useState, useEffect, useCallback } from 'react';
import { Database, Search, Shield, ArrowRight, ChevronDown, ChevronUp, Loader2, Radio } from 'lucide-react';
import { hindsightService } from '../services/api';

const PRESET_QUERY = 'What happened when checkout-api deployed with DB_POOL_SIZE=15?';

export default function HindsightBar({
  latestRecall,
  currentNav,
  onOpenDeployCheck,
  onOpenIncidents,
}) {
  const [status, setStatus] = useState(null);
  const [connState, setConnState] = useState('loading');
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState(PRESET_QUERY);
  const [loading, setLoading] = useState(false);
  const [recallResults, setRecallResults] = useState([]);
  const [reflectAnswer, setReflectAnswer] = useState(null);
  const [error, setError] = useState(null);

  const refreshStatus = useCallback(async () => {
    try {
      const data = await hindsightService.status();
      setStatus(data);
      setConnState('connected');
    } catch (err) {
      const httpStatus = err?.response?.status;
      setConnState(httpStatus === 401 || httpStatus === 403 ? 'auth_required' : 'unavailable');
    }
  }, []);

  useEffect(() => {
    refreshStatus();
    const timer = setInterval(refreshStatus, 10000);
    return () => clearInterval(timer);
  }, [refreshStatus]);

  useEffect(() => {
    if (latestRecall?.memories?.length) {
      setRecallResults(latestRecall.memories);
      setExpanded(true);
      refreshStatus();
    }
  }, [latestRecall, refreshStatus]);

  const runRecallAndReflect = async (e) => {
    if (e) e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setLoading(true);
    setError(null);
    try {
      const [rec, ref] = await Promise.all([
        hindsightService.recall({ query: q, limit: 3 }),
        hindsightService.reflect({ query: q }),
      ]);
      setRecallResults(rec?.results || []);
      setReflectAnswer(ref || null);
      await refreshStatus();
    } catch (err) {
      const httpStatus = err?.response?.status;
      if (httpStatus === 401 || httpStatus === 403) {
        setError('Authentication required — sign in with your operator session token.');
      } else {
        setError('Memory query unavailable — verify the backend server is running.');
      }
    } finally {
      setLoading(false);
    }
  };

  const isCloud = connState === 'connected' && status?.mode === 'hindsight';
  const badgeLabel = connState === 'auth_required'
    ? 'Memory · Auth required'
    : connState === 'unavailable'
      ? 'Memory · Unavailable'
      : connState === 'loading'
        ? 'Memory · Connecting'
        : isCloud
          ? 'Hindsight Cloud'
          : 'Memory · Local offline';

  return (
    <section className="hs-bar" aria-label="Hindsight Agent Memory">
      <div className="hs-bar-row">
        <div className="hs-bar-meta">
          <span className={`hs-pill ${isCloud ? 'is-cloud' : 'is-local'}`} role="status">
            <span className="hs-dot" />
            {badgeLabel}
          </span>

          <span className="hs-kv">
            bank <code>{status?.bank_id || 'dejavu-ops'}</code>
          </span>

          <span className="hs-kv">
            retained <strong>{status?.retain_count ?? 0}</strong>
            <span className="hs-sep">/</span>
            recalls <strong>{status?.recall_count ?? 0}</strong>
            <span className="hs-sep">/</span>
            reflects <strong>{status?.reflect_count ?? 0}</strong>
          </span>

          {latestRecall?.action && (
            <span className="hs-live-tag">
              <Radio size={11} /> Recalled for: {latestRecall.action.slice(0, 44)}
            </span>
          )}
        </div>

        <div className="hs-bar-actions">
          {currentNav !== 'incidents' && (
            <button type="button" className="hs-btn" onClick={onOpenIncidents}>
              Incidents <ArrowRight size={11} />
            </button>
          )}
          {currentNav !== 'deploy' && (
            <button type="button" className="hs-btn" onClick={onOpenDeployCheck}>
              <Shield size={11} /> Deploy Check <ArrowRight size={11} />
            </button>
          )}
          <button
            type="button"
            className={`hs-btn hs-btn-primary ${expanded ? 'is-open' : ''}`}
            onClick={() => setExpanded((v) => !v)}
          >
            <Database size={11} />
            {expanded ? 'Close Memory' : 'Ask Hindsight'}
            {expanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="hs-drawer">
          <form onSubmit={runRecallAndReflect} className="hs-form">
            <input
              type="text"
              className="hs-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Query retained incident memories, actions, or DB pool failures..."
            />
            <button type="submit" className="hs-submit" disabled={loading}>
              {loading ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
              {loading ? 'Querying...' : 'Recall & Reflect'}
            </button>
          </form>

          {error && <div className="hs-error">{error}</div>}

          {(reflectAnswer || recallResults.length > 0) && (
            <div className="hs-results">
              {reflectAnswer && (
                <div className="hs-card">
                  <div className="hs-card-head">
                    <span>Synthesis · {reflectAnswer.source}</span>
                    <button type="button" className="hs-link-btn" onClick={onOpenDeployCheck}>
                      Verify in Deploy Check <ArrowRight size={11} />
                    </button>
                  </div>
                  <p className="hs-card-body">{reflectAnswer.answer}</p>
                </div>
              )}

              {recallResults.length > 0 && (
                <div className="hs-card">
                  <div className="hs-card-head">
                    <span>Recalled Memories ({recallResults.length})</span>
                  </div>
                  <ul className="hs-mem-list">
                    {recallResults.map((mem, idx) => (
                      <li key={idx}>
                        <span className="hs-mem-type">{mem.type || 'memory'}</span>
                        <span>{mem.text}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
