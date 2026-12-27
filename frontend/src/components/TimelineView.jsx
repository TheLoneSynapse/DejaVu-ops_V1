import React, { useEffect, useRef } from 'react';
import { format } from 'date-fns';
import { motion } from 'framer-motion';
import { Activity, Users } from 'lucide-react';

export default function TimelineView({
  events,
  predictions,
  typeConfig,
  sourceConfig,
  containerVariants,
  itemVariants,
}) {
  const scrollRef = useRef(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [events.length, predictions.length]);

  return (
    <div className="max-w-[820px] mx-auto" ref={scrollRef}>
      {events.length === 0 ? (
        <div className="text-center py-20">
          <div className="w-9 h-9 rounded-md flex items-center justify-center mx-auto mb-4" style={{ background: 'var(--elevated)', border: '1px solid var(--border)' }}>
            <Activity size={16} style={{ color: 'var(--text-muted)' }} />
          </div>
          <p className="text-[12.5px] font-medium" style={{ color: 'var(--text-secondary)' }}>No events yet</p>
          <p className="text-[11.5px] mt-1" style={{ color: 'var(--text-muted)' }}>Submit an event below to get started</p>
        </div>
      ) : (
        <div className="timeline-container">
          <div className="timeline-axis" />
          <motion.div variants={containerVariants} initial="hidden" animate="visible" className="space-y-2">
            {events.map((evt, i) => {
              const tc = typeConfig[evt.type] || typeConfig.action;
              const sc = sourceConfig[evt.source] || sourceConfig.slack;
              const TypeIcon = tc.icon;
              const SourceIcon = sc.icon;
              const parsed = evt.timestamp ? new Date(evt.timestamp) : null;
              const timeLabel = parsed && !Number.isNaN(parsed.getTime()) ? format(parsed, 'HH:mm:ss') : '—';
              return (
                <motion.div
                  key={evt.id || i}
                  variants={itemVariants}
                  className="relative"
                >
                  <div className={`timeline-node ${evt.type}`} />
                  <div className="timeline-card">
                    <div className="flex items-start gap-2.5">
                      <div className="event-icon">
                        <TypeIcon size={12} />
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-1.5 mb-1 flex-wrap">
                          <span className={`tag tag-${evt.type}`}>{tc.label}</span>
                          <span className={`tag tag-${evt.source}`}>
                            <SourceIcon size={9} /> {sc.label}
                          </span>
                          <span className="text-[10px] font-mono" style={{ color: 'var(--text-muted)' }}>
                            {timeLabel}
                          </span>
                        </div>
                        <p className="text-[12.5px] leading-relaxed" style={{ color: 'var(--text-primary)' }}>{evt.content}</p>
                        <div className="flex items-center gap-3 mt-2 text-[10.5px] font-mono" style={{ color: 'var(--text-muted)' }}>
                          <span className="flex items-center gap-1"><Users size={9} /> {evt.actor}</span>
                          {evt.is_synthetic && <span>synthetic</span>}
                          {evt.confidence < 1 && <span>partial signal</span>}
                        </div>
                      </div>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </motion.div>
        </div>
      )}
    </div>
  );
}
