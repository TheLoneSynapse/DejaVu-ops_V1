import React from 'react';
import { motion } from 'framer-motion';
import { Brain, Database, Loader2, Play, Plus, Shield, TrendingUp } from 'lucide-react';

export default function EmptyState({ onNew, onSeed, onReplay, seeding, replaying }) {
  return (
    <div className="empty-state">
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
        className="text-center max-w-lg px-6"
      >
        <div className="w-12 h-12 rounded-2xl flex items-center justify-center mx-auto mb-5" style={{ background: 'var(--card)', border: '1px solid var(--line)', boxShadow: 'var(--shadow-sm)' }}>
          <Brain size={20} style={{ color: 'var(--ink-2)' }} />
        </div>

        <h2 className="text-[20px] font-semibold mb-2" style={{ letterSpacing: '-0.02em' }}>Welcome to DejaVu Ops</h2>
        <p className="text-[12.5px] mb-8 leading-relaxed" style={{ color: 'var(--text-muted)' }}>
          Incident memory with evidence-backed advisory retrieval and deterministic pre-merge deployment guardrails.
        </p>

        <div className="flex gap-2 justify-center flex-wrap">
          <button onClick={onNew} className="btn btn-primary">
            <Plus size={13} /> Create incident
          </button>
          <button onClick={onReplay} disabled={replaying} className="btn btn-ghost">
            {replaying ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />}
            Synthetic replay
          </button>
          <button onClick={onSeed} disabled={seeding} className="btn btn-ghost">
            {seeding ? <Loader2 size={12} className="animate-spin" /> : <Database size={11} />}
            Load demo
          </button>
        </div>

        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.15 }}
          className="mt-10 grid grid-cols-1 sm:grid-cols-3 gap-2 text-left"
        >
          {[
            { icon: Brain, label: 'Evidence-backed', desc: 'Advisory recall with provenance' },
            { icon: Shield, label: 'Scoped & redacted', desc: 'OCR redaction & strict env isolation' },
            { icon: TrendingUp, label: 'Feedback-ranked', desc: 'Bounded, reversible team feedback' },
          ].map((f) => (
            <div key={f.label} className="glass-card p-3">
              <f.icon size={13} style={{ color: 'var(--text-muted)' }} />
              <p className="text-[11.5px] font-medium mt-2">{f.label}</p>
              <p className="text-[10.5px] leading-relaxed mt-0.5" style={{ color: 'var(--text-muted)' }}>{f.desc}</p>
            </div>
          ))}
        </motion.div>
      </motion.div>
    </div>
  );
}
