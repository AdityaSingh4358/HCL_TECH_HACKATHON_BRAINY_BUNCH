import { useState } from 'react';
import { Button, Notice } from '../../components/ui.jsx';
import { feedbackLabels } from './analysisFormat.js';
import { useTicketAction } from './useTicketAction.js';

export default function FeedbackControls({ ticketId, analysisId, targetType, targetId, title, onSaved }) {
  const { run, pending, error } = useTicketAction();
  const [saved, setSaved] = useState(null);

  function submit(decision) {
    run(`/tickets/${encodeURIComponent(ticketId)}/feedback`, {
      method: 'POST', body: { analysisId, targetType, targetId, decision },
    }, (feedback) => {
      setSaved(feedback.decision);
      onSaved();
    });
  }

  return (
    <div className="analysis-feedback">
      <div className="feedback-buttons" role="group" aria-label={`Feedback for ${title}`} aria-busy={pending}>
        {Object.entries(feedbackLabels).map(([decision, label]) => (
          <Button key={decision} variant="secondary" aria-pressed={saved === decision}
            disabled={pending || saved === decision} onClick={() => submit(decision)}>{label}</Button>
        ))}
      </div>
      {pending && <span className="action-status" role="status">Saving feedback…</span>}
      {!pending && saved && !error && <span className="action-status" role="status">Recorded as {feedbackLabels[saved]}.</span>}
      {error && <Notice title="Could not save feedback">{error}</Notice>}
    </div>
  );
}
