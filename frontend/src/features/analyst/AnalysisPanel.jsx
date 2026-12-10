import { Copy } from 'lucide-react';
import { Notice, StatusBadge } from '../../components/ui.jsx';
import { formatConfidence, formatTicketTimestamp, hasSupportedRecommendations, reviewActions } from './analysisFormat.js';
import FeedbackControls from './FeedbackControls.jsx';

export default function AnalysisPanel({ ticket, onFeedbackSaved }) {
  const { analysis, analysisStatus, analysisErrorCode } = ticket;
  const result = analysis?.result;
  const matches = result?.matches ?? [];
  const recommendations = result?.recommendations ?? [];
  const hasRecommendations = hasSupportedRecommendations(result);

  return (
    <section className="analysis-panel" aria-labelledby="analysis-heading">
      <div className="surface surface-body">
        <div className="analysis-header">
          <div><h2 id="analysis-heading">Ticket analysis</h2>
            {analysis && <p>Version {analysis.analysisVersion} · {formatTicketTimestamp(analysis.analyzedAt)}</p>}
          </div>
          <div className="analysis-tags"><StatusBadge status={analysisStatus} />
            {analysis?.source === 'mock' && <span className="queue-flag flag-demo">Synthetic test fixture</span>}
          </div>
        </div>
        {!result && (analysisStatus === 'needs_review'
          ? <Notice title="Human review required">
            {analysisErrorCode ? `Automated analysis could not finish (${analysisErrorCode}).` : 'Automated analysis could not finish.'}
          </Notice>
          : <p className="analysis-note">{analysisStatus === 'in_progress' ? 'Analysis is in progress.' : 'No analysis has been recorded.'}</p>)}
        {result && <>
          <dl className="analysis-summary">
            {Object.entries({ 'Predicted category': result.classification?.category,
              'Predicted subcategory': result.classification?.subcategory, 'Predicted priority': result.classification?.priority,
              Intent: result.classification?.intent, 'Overall analysis confidence': formatConfidence(result.confidence),
              'Classification confidence': formatConfidence(result.classification?.confidence) })
              .map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}
          </dl>
          {result.classification?.basis && <p className="analysis-note">{result.classification.basis}</p>}
          {!hasRecommendations && <Notice title="Human review required">
            {result.review ? `${reviewActions[result.review.action] ?? 'Manual review'}. ${result.review.reason}`
              : 'There is insufficient evidence for a supported resolution.'}
          </Notice>}
        </>}
      </div>
      {result && <>
        <section className="surface surface-body" aria-labelledby="matches-heading">
          <h2 id="matches-heading">Historical matches</h2>
          {matches.length ? <ol className="analysis-results">{matches.map((match, index) => (
            <li key={`${match.ticketId}:${index}`}>
              <div className="analysis-item-header"><h3>{match.title}</h3>
                <span className="queue-confidence">{formatConfidence(match.similarity)} similarity</span></div>
              <code>{match.ticketId}</code>
              {match.similarity >= analysis.potentialDuplicateThreshold && <span className="queue-flag flag-duplicate analysis-duplicate">
                <Copy size={13} aria-hidden="true" />Potential duplicate</span>}
              <p>{match.reason}</p>
              <FeedbackControls ticketId={ticket.id} analysisId={analysis.analysisId} targetType="match"
                targetId={match.ticketId} title={match.title} onSaved={onFeedbackSaved} />
            </li>
          ))}</ol> : <p className="analysis-note">No historical matches were returned.</p>}
        </section>
        {hasRecommendations && <section className="surface surface-body" aria-labelledby="recommendations-heading">
          <div className="analysis-header"><h2 id="recommendations-heading">Recommendations and evidence</h2>
            <span className="analysis-score">Overall analysis confidence <strong>{formatConfidence(result.confidence)}</strong></span>
          </div>
          <ol className="analysis-results">{recommendations.map((recommendation, index) => (
            <li key={`${recommendation.id}:${index}`}>
              <h3>{recommendation.title}</h3>
              <ol className="analysis-steps">{recommendation.steps.map((step, stepIndex) => <li key={stepIndex}>{step}</li>)}</ol>
              <ul className="evidence-list" aria-label="Source evidence">{recommendation.evidence.map((evidence, evidenceIndex) => (
                <li key={`${evidence.sourceId}:${evidenceIndex}`}>
                  <div>{evidence.sourceType === 'ticket' ? 'Historical ticket' : 'Knowledge source'} <code>{evidence.sourceId}</code></div>
                  <blockquote>{evidence.excerpt}</blockquote><p><strong>Supporting reason</strong> {evidence.rationale}</p>
                </li>
              ))}</ul>
              <FeedbackControls ticketId={ticket.id} analysisId={analysis.analysisId} targetType="recommendation"
                targetId={recommendation.id} title={recommendation.title} onSaved={onFeedbackSaved} />
            </li>
          ))}</ol>
        </section>}
      </>}
    </section>
  );
}
