import { useState } from 'react';
import { Button, Notice, StatusBadge } from '../../components/ui.jsx';
import { hasSupportedRecommendations } from './analysisFormat.js';
import { useTicketAction } from './useTicketAction.js';

export default function ResolutionActions({ ticket, onUpdate }) {
  const { run, pending, error } = useTicketAction();
  const [validation, setValidation] = useState('');
  const [success, setSuccess] = useState('');
  const ticketPath = `/tickets/${encodeURIComponent(ticket.id)}`;
  const canUseAnalysis = hasSupportedRecommendations(ticket.analysis?.result);
  const isResolved = ticket.status === 'resolved';

  function changeStatus(status) {
    setSuccess('');
    setValidation('');
    run(`${ticketPath}/status`, { method: 'PATCH', body: { status } }, (updated) => {
      onUpdate(updated);
      setSuccess(status === 'open' ? 'Ticket moved back to open.' : 'Ticket marked in progress.');
    });
  }

  function resolve(event) {
    event.preventDefault();
    setSuccess('');
    const form = new FormData(event.currentTarget);
    const summary = form.get('resolutionSummary').trim();
    if (!summary || summary.length > 4000) {
      setValidation('Enter a resolution summary between 1 and 4,000 characters.');
      event.currentTarget.elements.namedItem('resolutionSummary').focus();
      return;
    }
    setValidation('');
    const body = { resolutionSummary: summary };
    if (canUseAnalysis && form.get('mode') === 'ai_assisted') {
      body.mode = 'ai_assisted';
      body.analysisId = ticket.analysis.analysisId;
    }
    run(`${ticketPath}/resolution`, { method: 'POST', body }, (resolution) => {
      onUpdate({ status: 'resolved', resolvedAt: resolution.resolvedAt,
        resolution: { mode: resolution.mode, summary: resolution.resolutionSummary } });
      setSuccess('Resolution recorded.');
    });
  }

  return (
    <section className="surface surface-body resolution-actions" aria-labelledby="resolution-actions-heading" aria-busy={pending}>
      <div className="analysis-header"><h2 id="resolution-actions-heading">Resolution actions</h2><StatusBadge status={ticket.status} /></div>
      {(error || validation) && <Notice title="Could not update the ticket">{validation || error}</Notice>}
      {pending && <p className="action-status" role="status">Saving ticket update…</p>}
      {success && <p className="action-status" role="status">{success}</p>}
      {isResolved ? <p className="analysis-note">The recorded resolution appears in the ticket details.</p> : <>
        <div className="resolution-status-controls">
          {ticket.status === 'open'
            ? <Button variant="secondary" disabled={pending} onClick={() => changeStatus('in_progress')}>Mark in progress</Button>
            : <Button variant="secondary" disabled={pending} onClick={() => changeStatus('open')}>Move back to open</Button>}
        </div>
        <form className="resolution-form" noValidate onSubmit={resolve}>
          <fieldset disabled={pending}>
            <div className="field"><label htmlFor="resolution-summary">Resolution summary</label>
              <textarea id="resolution-summary" name="resolutionSummary" rows={4} required maxLength={4000}
                aria-invalid={Boolean(validation)} aria-describedby="resolution-summary-help" />
              <p className="field-help" id="resolution-summary-help">The employee can read this summary.</p>
            </div>
            {canUseAnalysis && <div className="field"><label htmlFor="resolution-mode">Resolution mode</label>
              <select id="resolution-mode" name="mode" defaultValue="manual">
                <option value="manual">Manual</option><option value="ai_assisted">Used an AI recommendation</option>
              </select>
            </div>}
            <Button type="submit" disabled={pending}>Record resolution</Button>
          </fieldset>
        </form>
      </>}
    </section>
  );
}
