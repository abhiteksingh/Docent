import { useState } from 'react';
import API_BASE from '../api';
import Popup from './Popup';

const EMPTY = { name: '', email: '', message: '' };

export default function ContactForm({ open, onClose }) {
  const [form, setForm] = useState(EMPTY);
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');
  if (!open) return null;

  const field = name => ({ name, required: true, readOnly: sending, value: form[name], onChange: event => setForm({ ...form, [name]: event.target.value }) });
  const close = () => {
    setSent(false);
    setError('');
    onClose();
  };
  const send = async (event) => {
    event.preventDefault();
    if (sending) return;
    setSending(true);
    setError('');
    try {
      const response = await fetch(`${API_BASE}/contact`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(form),
      });
      if (response.status === 429) {
        setError("The form can't take another message right now. Please try again in 10 minutes.");
        return;
      }
      if (!response.ok) throw new Error('Contact request failed');
      setForm(EMPTY);
      setSent(true);
    } catch {
      setError("Your message couldn't be sent. Please try again later.");
    } finally {
      setSending(false);
    }
  };

  return (
    <Popup label="Contact us" onClose={close}>
      <h2>Contact us</h2>
      {sent ? (
        <>
          <p role="status">Thanks, your message was sent.</p>
          <div className="end"><button type="button" className="main" onClick={close}>Close</button></div>
        </>
      ) : (
        <form onSubmit={send}>
          <label>Name<input type="text" maxLength={100} autoComplete="name" {...field('name')} /></label>
          <label>Email<input type="email" maxLength={254} autoComplete="email" {...field('email')} /></label>
          <label>Message<textarea maxLength={5000} {...field('message')} /></label>
          {error && <p className="wrong" role="alert">{error}</p>}
          <div className="end">
            <button type="button" onClick={close}>Close</button>
            <button type="submit" className="main" disabled={sending}>{sending ? 'Sending…' : 'Send'}</button>
          </div>
        </form>
      )}
    </Popup>
  );
}
