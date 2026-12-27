import React, { useState } from 'react';
import { intelligenceService } from '../services/api';

export default function IncidentEvidence({ incident }) {
  const [scope, setScope] = useState({ service: 'local', environment: 'local' });
  const [matches, setMatches] = useState([]);
  const [selected, setSelected] = useState(null);
  const [proposal, setProposal] = useState(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  const run = async (work) => {
    setBusy(true);
    setMessage('');
    try {
      await work();
    } catch (error) {
      const detail = error?.response?.data?.detail;
      setMessage(typeof detail === 'string' ? detail : 'Incident evidence request failed.');
    } finally {
      setBusy(false);
    }
  };

  const submit = (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    form.elements.admin.value = '';
    run(async () => {
      const evidence = fields.get('evidence');
      const record = await intelligenceService.submit({
        incident_id: incident.id, title: incident.title, ...scope,
        symptoms: [evidence], evidence_references: [{ ref_id: 'incident-note', kind: 'log', summary: evidence }],
        provenance: { is_synthetic: fields.has('synthetic') || Boolean(incident.is_synthetic) },
      }, fields.get('admin'));
      setSelected(record.incident_id);
      setProposal(null);
      setMessage('Evidence submitted for review; not verified.');
    });
  };

  const verify = (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    form.elements.reviewer.value = '';
    run(async () => {
      const record = await intelligenceService.verify(incident.id, {
        evidence_ids: ['incident-note'], root_cause: fields.get('cause'),
        allocation: Number(fields.get('allocation')), allocation_source: fields.get('source'),
      }, fields.get('reviewer'));
      setSelected(record.incident_id);
      setProposal(null);
      setMessage(record.provenance.is_synthetic ? 'Synthetic evidence reviewed; not operational proof.' : 'Evidence reviewed.');
    });
  };

  return (
    <section className="glass-panel p-4" aria-label="Incident evidence">
      <h2>Incident evidence</h2>
      <p>Scope and review apply to structured evidence, not the classic incident timeline.</p>
      <div className="flex flex-wrap gap-2">
        {['service', 'environment'].map((field) => (
          <label key={field}>{field}
            <input className="glass-input" value={scope[field]} onChange={(event) => {
              setScope({ ...scope, [field]: event.target.value });
              setMatches([]); setSelected(null); setProposal(null);
            }} maxLength={60} disabled={busy} />
          </label>
        ))}
      </div>
      <details>
        <summary>Submit evidence for this incident</summary>
        <form className="flex flex-wrap gap-2" onSubmit={submit}>
          <label>Evidence note <input className="glass-input" name="evidence" required maxLength={1000} /></label>
          <label><input type="checkbox" name="synthetic" defaultChecked /> Synthetic evidence</label>
          <label>Administrator token <input className="glass-input" name="admin" type="password" required /></label>
          <button className="hw-btn" disabled={busy}>Submit evidence</button>
        </form>
      </details>
      <details>
        <summary>Review submitted evidence</summary>
        <form className="flex flex-wrap gap-2" onSubmit={verify}>
          <label>Root cause <input className="glass-input" name="cause" required maxLength={2000} /></label>
          <label>Connection allocation <input className="glass-input" name="allocation" type="number" min="1" required /></label>
          <label>Allocation source <input className="glass-input" name="source" required maxLength={500} /></label>
          <label>Reviewer key <input className="glass-input" name="reviewer" type="password" required /></label>
          <button className="hw-btn" disabled={busy}>Verify evidence</button>
        </form>
      </details>
      <form className="flex flex-wrap gap-2" onSubmit={(event) => {
        event.preventDefault();
        const query = new FormData(event.currentTarget).get('query');
        run(async () => {
          const result = await intelligenceService.retrieve({ ...scope, query_text: query });
          setMatches(result.recommendations);
          setMessage(result.abstained ? result.abstention_reason : 'Evidence found; recommendations are advisory.');
        });
      }}>
        <label>Search evidence <input className="glass-input" name="query" required /></label>
        <button className="hw-btn" disabled={busy}>Retrieve evidence</button>
      </form>
      <ul>
        {matches.map((match) => (
          <li key={match.incident_id}>
            <strong>{match.title}</strong> — {match.is_synthetic ? 'Synthetic' : match.verification_status}
            <p>{match.retrieval_reasons.join(' · ')}</p>
            {match.verification_steps.map((step) => <p key={step}>{step}</p>)}
            <button className="hw-btn" disabled={busy} onClick={() => setSelected(match.incident_id)}>Select for draft</button>
            {['useful', 'irrelevant'].map((vote) => (
              <button className="hw-btn" key={vote} disabled={busy} onClick={() => run(async () => {
                const result = await intelligenceService.feedback({ ...scope, incident_id: match.incident_id, vote });
                setMessage(result.duplicate ? 'Feedback already recorded.' : 'Feedback recorded.');
              })}>{vote === 'useful' ? 'Useful evidence' : 'Irrelevant evidence'}</button>
            ))}
          </li>
        ))}
      </ul>
      {selected && <form className="flex flex-wrap gap-2" onSubmit={(event) => {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        run(async () => {
          setProposal(await intelligenceService.propose({
            incident_id: selected, rule_id: fields.get('rule'), manifests: [fields.get('manifest')],
          }));
          setMessage('Draft created. Review required; nothing was deployed.');
        });
      }}>
        <label>Rule ID <input className="glass-input" name="rule" required /></label>
        <label>Manifest path <input className="glass-input" name="manifest" required /></label>
        <button className="hw-btn" disabled={busy}>Propose guardrail</button>
      </form>}
      {message && <p role="status">{message}</p>}
      {proposal && <>
        {proposal.audit.is_synthetic && <p>Synthetic draft — not operational evidence.</p>}
        <pre className="overflow-auto">{JSON.stringify(proposal.draft_rule, null, 2)}</pre>
      </>}
    </section>
  );
}
