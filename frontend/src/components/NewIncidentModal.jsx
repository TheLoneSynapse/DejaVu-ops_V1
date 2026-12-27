import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { Loader2, Terminal, X, Zap } from 'lucide-react';

export default function NewIncidentModal({ onClose, onCreate }) {
  const [title, setTitle] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!title.trim()) return;
    setLoading(true);
    try { await onCreate(title.trim()); }
    finally { setLoading(false); }
  };

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="modal-overlay"
      onClick={onClose}
    >
      <motion.div
        initial={{ opacity: 0, scale: 0.92, y: 16 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.96, y: 8 }}
        transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
        className="glass-panel p-6 w-full max-w-md"
        style={{ background: 'var(--surface)', boxShadow: '0 18px 50px rgba(0,0,0,0.55)' }}
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center justify-between mb-7">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-md flex items-center justify-center" style={{ background: 'var(--elevated)', border: '1px solid var(--border)' }}>
              <Terminal size={14} style={{ color: 'var(--text-secondary)' }} />
            </div>
            <h2 className="text-[14px] font-semibold">New incident</h2>
          </div>
          <button onClick={onClose} style={{ color: 'var(--text-muted)' }} className="hover:text-white transition-colors p-1 rounded-lg hover:bg-white/5"><X size={18} /></button>
        </div>
        <form onSubmit={handleSubmit}>
          <label className="text-[11px] font-bold uppercase tracking-widest mb-2 block" style={{ color: 'var(--text-muted)' }}>Incident Title</label>
          <input
            type="text"
            value={title}
            onChange={e => setTitle(e.target.value)}
            placeholder="Payment API returning 500 errors..."
            className="glass-input mb-6"
            autoFocus
          />
          <div className="flex justify-end gap-2.5">
            <button type="button" onClick={onClose} className="btn btn-ghost">Cancel</button>
            <motion.button
              type="submit"
              disabled={!title.trim() || loading}
              className="btn btn-primary"
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.98 }}
            >
              {loading ? <Loader2 size={14} className="animate-spin" /> : <Zap size={14} />}
              Create
            </motion.button>
          </div>
        </form>
      </motion.div>
    </motion.div>
  );
}
