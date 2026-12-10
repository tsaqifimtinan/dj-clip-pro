import { useState, type FormEvent, type SyntheticEvent } from 'react';
import { createPortal } from 'react-dom';

const KEY = import.meta.env.VITE_WEB3FORMS_KEY?.trim();
const CONTACT_EMAIL = import.meta.env.VITE_CONTACT_EMAIL?.trim() ?? '';
const SUBJECT = 'DJ Clip Pro demo request';

type Status = 'idle' | 'sending' | 'sent' | 'failed';

const showModal = (dialog: HTMLDialogElement | null) => dialog?.showModal();
const closeDialog = (e: SyntheticEvent<HTMLElement>) => e.currentTarget.closest('dialog')?.close();

function EmailLink({ message = '' }: { message?: string }) {
  const body = message && `&body=${encodeURIComponent(message)}`;
  return (
    <a href={`mailto:${CONTACT_EMAIL}?subject=${encodeURIComponent(SUBJECT)}${body}`} style={{ color: 'var(--link)', fontWeight: 700 }}>
      {CONTACT_EMAIL ? `send an email to ${CONTACT_EMAIL}` : 'send an email'}
    </a>
  );
}

function RequestDemoDialog({ onClose }: { onClose: () => void }) {
  const [status, setStatus] = useState<Status>('idle');
  const [message, setMessage] = useState('');

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    if (fields.botcheck) return setStatus('sent');   // honeypot: people never see this box, so don't send, and don't tell the bot
    setMessage(String(fields.message));
    setStatus('sending');
    try {
      const res = await fetch('https://api.web3forms.com/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify({ ...fields, access_key: KEY, subject: SUBJECT }),
        signal: AbortSignal.timeout(15_000),
      });
      const data = await res.json();
      if (!res.ok || !data.success) throw new Error(data.message || `HTTP ${res.status}`);
      setStatus('sent');
    } catch (err) {
      console.error('[demo] Request could not be sent:', err);
      setStatus('failed');
    }
  };

  const sending = status === 'sending';
  const closeButton = <button type="button" className="btn-confirm-cancel" onClick={closeDialog}>Close</button>;

  return (
    // Native modal dialog: focus trap, Escape and focus return come from the browser.
    <dialog
      ref={showModal}
      onClose={onClose}
      aria-labelledby="request-demo-title"
      className="custom-confirm-modal-overlay"
      style={{ width: '100%', height: '100%', maxWidth: 'none', maxHeight: 'none', border: 'none' }}
    >
      <div className="custom-confirm-modal-card" style={{ alignItems: 'stretch', textAlign: 'left', maxHeight: '100%', overflowY: 'auto' }}>
        <h2 id="request-demo-title" className="confirm-modal-title">Request a demo</h2>

        {status === 'sent' ? (
          <>
            <p role="status" className="confirm-modal-desc">Thanks, your request was sent.</p>
            <div className="confirm-modal-actions">{closeButton}</div>
          </>
        ) : !KEY ? (
          <>
            <p className="confirm-modal-desc">The request form is not available right now. You can <EmailLink /> instead.</p>
            <div className="confirm-modal-actions">{closeButton}</div>
          </>
        ) : (
          <form onSubmit={submit}>
            <p className="confirm-modal-desc">Leave your details to see DJ Clip Pro run on your own set.</p>
            <fieldset disabled={sending} style={{ border: 'none', display: 'flex', flexDirection: 'column', gap: 'var(--space-20)', marginBottom: 'var(--space-20)' }}>
              <label className="dj-options-label">
                Name
                <input name="name" className="form-input" autoComplete="name" required maxLength={100} pattern=".*\S.*" title="Enter your name" />
              </label>
              <label className="dj-options-label">
                Email
                <input name="email" type="email" className="form-input" autoComplete="email" required maxLength={254}
                  pattern="[^@\s]+@[^@\s]+\.[^@\s]+" title="Enter a full address, like name@example.com" />
              </label>
              <label className="dj-options-label">
                Message (optional)
                <textarea name="message" className="form-input" rows={4} maxLength={2000} style={{ resize: 'vertical' }} />
              </label>
              <input type="checkbox" name="botcheck" tabIndex={-1} autoComplete="off" aria-hidden="true" style={{ display: 'none' }} />
            </fieldset>
            {status === 'failed' && (
              <p role="alert" className="body-16" style={{ color: 'var(--error)', marginBottom: 'var(--space-20)' }}>
                Your request could not be sent. Try again, or <EmailLink message={message} />.
              </p>
            )}
            <div className="confirm-modal-actions">
              {closeButton}
              <button type="submit" className="glowing-btn big-render-cta" disabled={sending}>
                {sending ? 'Sending…' : 'Send request'}
              </button>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
}

export function RequestDemoButton({ className }: { className: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={className} onClick={() => setOpen(true)}>Request a demo</button>
      {open && createPortal(<RequestDemoDialog onClose={() => setOpen(false)} />, document.body)}
    </>
  );
}
