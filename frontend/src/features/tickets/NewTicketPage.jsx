import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Send } from 'lucide-react';
import { Link, useNavigate } from 'react-router';
import { Button, Notice, PageHeading } from '../../components/ui.jsx';
import { useAuth } from '../auth/AuthProvider.jsx';
import { ticketFields, validateTicketDraft } from './ticketDraft.js';

const ticketsPath = '/employee/tickets';

function TicketField({ name, error }) {
  const { label, required, rows, maxLength, placeholder, help } = ticketFields[name];
  const Input = rows ? 'textarea' : 'input';
  const describedBy = [help && `${name}-help`, error && `${name}-error`].filter(Boolean).join(' ');
  return (
    <div className="field">
      <label htmlFor={name}>{label}{required && <span className="field-required" aria-hidden="true"> *</span>}</label>
      <Input id={name} name={name} rows={rows} required={required} maxLength={maxLength} placeholder={placeholder}
        aria-invalid={Boolean(error)} aria-describedby={describedBy || undefined} />
      {help && <p className="field-help" id={`${name}-help`}>{help}</p>}
      {error && <p className="field-error" id={`${name}-error`}>{error}</p>}
    </div>
  );
}

export default function NewTicketPage() {
  const { request } = useAuth();
  const navigate = useNavigate();
  const submission = useRef(null);
  const activeRequest = useRef(null);
  const [errors, setErrors] = useState({});
  const [message, setMessage] = useState('');
  const [pending, setPending] = useState(false);
  useEffect(() => () => activeRequest.current?.abort(), []);

  async function submit(event) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const { body, errors: invalid } = validateTicketDraft(new FormData(form));
    setMessage('');
    setErrors(invalid);
    const firstInvalid = Object.keys(invalid)[0];
    if (firstInvalid) {
      form.elements.namedItem(firstInvalid)?.focus();
      return;
    }

    const fingerprint = JSON.stringify(body);
    if (submission.current?.fingerprint !== fingerprint) {
      const random = crypto.getRandomValues(new Uint8Array(16));
      const key = Array.from(random, (byte) => byte.toString(16).padStart(2, '0')).join('');
      submission.current = { fingerprint, key };
    }
    const controller = new AbortController();
    activeRequest.current = controller;
    setPending(true);
    try {
      const ticket = await request('/tickets', { method: 'POST', body, idempotencyKey: submission.current.key,
        signal: controller.signal });
      if (controller.signal.aborted) return;
      navigate(`${ticketsPath}/${encodeURIComponent(ticket.id)}`, { state: { submittedTicketId: ticket.id } });
    } catch (failure) {
      if (controller.signal.aborted) return;
      const fields = {};
      for (const detail of failure.details ?? []) {
        if (typeof detail?.field !== 'string') continue;
        const name = detail.field.split('.')[0];
        if (Object.hasOwn(ticketFields, name)) fields[name] = detail.message;
      }
      setErrors(fields);
      setMessage(failure.message);
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return (
    <>
      <Link className="back-link" to={ticketsPath}><ArrowLeft aria-hidden="true" size={16} />Back to my tickets</Link>
      <PageHeading title="New ticket" description="Describe the issue so the service desk can help." />
      <form className="surface ticket-form" aria-busy={pending} noValidate onSubmit={submit}>
        <div className="ticket-form-body">
          {(message || Object.keys(errors).length > 0) && <Notice title="Could not submit ticket">
            {message || 'Check the highlighted fields and try again.'}
          </Notice>}
          <fieldset disabled={pending}>
            <TicketField name="title" error={errors.title} />
            <TicketField name="description" error={errors.description} />
            <TicketField name="symptoms" error={errors.symptoms} />
            <div className="ticket-field-grid">
              {['application', 'affectedService', 'environment'].map((name) => <TicketField key={name} name={name} error={errors[name]} />)}
            </div>
            <TicketField name="businessImpact" error={errors.businessImpact} />
          </fieldset>
        </div>
        <div className="ticket-form-footer">
          <Link to={ticketsPath} className="button button-secondary">Cancel</Link>
          <Button type="submit" disabled={pending}>
            {!pending && <Send aria-hidden="true" size={17} />}{pending ? 'Submitting ticket…' : 'Submit ticket'}
          </Button>
        </div>
      </form>
    </>
  );
}
